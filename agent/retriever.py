"""Tiny keyword-search retriever over the seed docs.

No embeddings/vector store — for a one-day hackathon over ~3 small docs,
substring/keyword overlap is plenty and is trivially explainable to judges.
Swap for OpenSearch/embeddings if this ever needs to scale past a demo.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path

SEED_DIR = Path(__file__).resolve().parent.parent / "seed" / "docs"


@dataclass
class Chunk:
    source: str
    text: str


def _load_chunks() -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(SEED_DIR.glob("*.md")):
        for para in path.read_text().split("\n\n"):
            para = para.strip()
            if para:
                chunks.append(Chunk(source=path.name, text=para))
    for path in sorted(SEED_DIR.glob("*.json")):
        for msg in json.loads(path.read_text()):
            text = f"[{msg['channel']}] {msg['user']} ({msg['date']}): {msg['text']}"
            chunks.append(Chunk(source=path.name, text=text))
    return chunks


_CHUNKS = _load_chunks()


def _score(query: str, text: str) -> int:
    q_words = set(re.findall(r"[a-z0-9]+", query.lower()))
    t_words = set(re.findall(r"[a-z0-9]+", text.lower()))
    return len(q_words & t_words)


def search(query: str, top_k: int = 3, min_score: int = 1) -> list[Chunk]:
    scored = [(_score(query, c.text), c) for c in _CHUNKS]
    scored = [(s, c) for s, c in scored if s >= min_score]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [c for _, c in scored[:top_k]]
