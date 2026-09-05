"""BM25 retrieval over the chunk corpus.

Replaces the old keyword-overlap scorer: raw overlap ranks by how many words
two texts share, so every chunk containing "security"/"policy"/"data" scored
high — exactly the words that appear in all 15 Regodit docs. BM25's IDF term
discounts corpus-wide words and rewards the discriminating ones.

The BM25 score is used for RANKING ONLY. It is never a confidence signal and
never auto-fills a field — that decision belongs to the grounding pass.
"""
import re
from dataclasses import dataclass, field

from rank_bm25 import BM25Okapi

from agent import corpus

_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


@dataclass
class Hit:
    source: str
    section: str
    text: str
    score: float


@dataclass
class Retriever:
    chunks: list[dict] = field(default_factory=list)
    is_real: bool = False

    def __post_init__(self):
        self._bm25 = BM25Okapi([tokenize(f"{c['section']} {c['text']}") for c in self.chunks])

    @classmethod
    def load(cls) -> "Retriever":
        chunks, is_real = corpus.load_chunks()
        return cls(chunks=chunks, is_real=is_real)

    def build_query(self, card: dict) -> str:
        """Question text + card keywords + acronym expansions (both directions)."""
        parts = [card["question"], " ".join(card.get("keywords", []))]
        for acronym, expansion in (card.get("acronym_expansions") or {}).items():
            parts.append(f"{acronym} {expansion}")
        return " ".join(parts)

    def search(self, query: str, top_k: int = 8) -> list[Hit]:
        scores = self._bm25.get_scores(tokenize(query))
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        hits = []
        for i in ranked[:top_k]:
            if scores[i] <= 0:
                break
            c = self.chunks[i]
            hits.append(Hit(c["source"], c["section"], c["text"], float(scores[i])))
        return hits

    def search_for_conflicts(self, card: dict, top_k: int = 10) -> list[Hit]:
        """Question-driven hits, plus hits for any conflict axis that applies.

        Cross-source detection can only fire if both poles are retrieved, and the
        question's own words frequently reach only one of them.
        """
        from agent.llm import AXIS_PROBES, axes_for

        hits = self.search_diverse(self.build_query(card), top_k=top_k)
        seen = {(h.source, h.section, h.text[:80]) for h in hits}
        for axis in axes_for(card["question"]):
            probe = AXIS_PROBES.get(axis)
            if not probe:
                continue
            for hit in self.search_diverse(f"{card['question']} {probe}", top_k=6, per_source=2):
                key = (hit.source, hit.section, hit.text[:80])
                if key not in seen:
                    seen.add(key)
                    hits.append(hit)
        return hits

    def search_diverse(self, query: str, top_k: int = 10, per_source: int = 3) -> list[Hit]:
        """Top-k but capped per source, so >=2 distinct docs can surface.

        Without this cap one verbose document (the 932-line VAPT report) takes
        every slot and cross-source conflict detection can never fire.
        """
        seen: dict[str, int] = {}
        out = []
        for hit in self.search(query, top_k=top_k * 4):
            if seen.get(hit.source, 0) >= per_source:
                continue
            seen[hit.source] = seen.get(hit.source, 0) + 1
            out.append(hit)
            if len(out) >= top_k:
                break
        return out
