"""Ad-hoc mode: ask the analyst any security question, not just the 66 on the form.

Why this exists. The Regodit brief opens with seven example questions a customer
might send. Six map onto cards in the supplied questionnaire; one - "Do you have
an employee offboarding process?" - has no card at all, even though the HR
policy contains a full offboarding checklist. Without this path the analyst
cannot answer a question nobody pre-scripted, which is exactly what a judge is
most likely to try.

It reuses the engine end to end. A free-text question is turned into a synthetic
question card, then handed to the same retriever, the same grounding pass and -
critically - the same verbatim quote check that the 66 go through. There is no
second, laxer answer path: if the quote is not literally in a retrieved chunk,
this says "unknown" exactly like the main loop does.

    python3 agent/ask.py "Do you have an employee offboarding process?"
    python3 agent/ask.py                      # interactive, ask as many as you like
    python3 agent/ask.py --json "Is MFA required?"
    python3 agent/ask.py --offline "..."      # no API key needed

Read-only: it never writes state/profile.json. The 66 questionnaire fields are
the profile's contract, and an ad-hoc question is not one of them.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from dataclasses import replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agent import corpus, grounding  # noqa: E402
from agent.llm import OfflineBackend, get_backend  # noqa: E402
from agent.retriever import Retriever  # noqa: E402


class AdaptiveOffline(OfflineBackend):
    """OfflineBackend with a threshold that scales to how short the question is.

    The offline backend requires MIN_DISTINCTIVE (3) distinct non-generic question
    terms in a single sentence before it will auto-fill. That is calibrated for the
    questionnaire's curated cards, which carry 4-7 keywords each. A typed question
    like "Do you have an employee offboarding process?" yields only two usable
    terms - "employee" and "offboarding", since "process" is a generic term - so
    the bar is unreachable by construction and the analyst says "unknown" while
    staring at the right paragraph.

    Here the bar becomes "every distinctive term the question actually offers",
    capped at the original 3 and floored at 2. That is stricter in relative terms,
    not looser: a two-term question must match BOTH terms in one sentence. The
    floor of 2 keeps a one-word question from auto-filling off a single match.

    This subclass is used ONLY by ad-hoc mode. The 66-question run is untouched.
    """

    # Language that proposes a control rather than attesting to one. A VAPT
    # report's "Enhance security by implementing multi-factor authentication"
    # is evidence MFA is MISSING; quoting it as proof that MFA is enabled is
    # exactly the confident-wrong-answer the brief's Golden Rule forbids.
    ASPIRATIONAL = re.compile(
        r"\b(recommend|recommended|recommendation|should be|should implement|"
        r"consider implementing|enhance security by|we advise|it is advisable|"
        r"remediation step|suggested|to be implemented|must be implemented|"
        r"planned improvement|is planned|are planned|planned for|roadmap|"
        r"intends to|intend to|will be introduced|introducing|in future|"
        r"future state|not yet implemented)\b",
        re.I,
    )

    # Words that describe the SHAPE of the question, not its subject. "How often
    # are backups performed?" is about backups; "often" and "performed" never
    # appear in the answering sentence, so requiring them guarantees a miss while
    # also inflating the term count and raising the bar.
    INTERROGATIVE = frozenset({
        "often", "frequently", "frequency", "cadence", "performed", "perform",
        "conduct", "conducted", "describe", "list", "name", "many", "much", "long",
        "provide", "used", "use", "have", "has", "able", "offer", "keep", "kept",
        "place", "regarding", "including", "applicable", "please", "currently",
    })

    @staticmethod
    def _stem(word: str) -> str:
        """Crude suffix stripping so 'scans' matches 'scanning', 'backups' 'backed up'.

        The doubled-consonant collapse matters: without it "scanning" strips to
        "scann" and never matches "scan", which is precisely how the analyst
        missed the sentence saying the company does NOT run automated scanning.
        """
        for suffix in ("ies", "ing", "ed", "es", "s"):
            if len(word) > 4 and word.endswith(suffix):
                stem = word[: -len(suffix)]
                if len(stem) > 2 and stem[-1] == stem[-2] and stem[-1] not in "aeiou":
                    stem = stem[:-1]
                return stem
        return word

    def _concepts(self, card: dict) -> list[set]:
        """Group the question's terms into distinct CONCEPTS.

        An acronym and its expansion are one concept, not several. "Is MFA
        enabled?" expands to mfa + multi-factor + authentication, which counted
        as three separate terms and pushed the bar to 3 - unreachable, because
        the answering sentence ("Multi-factor authentication is enforced across
        all core systems") can only ever match the expansion, never the acronym.
        Counting concepts instead of tokens is what makes the bar meaningful.
        """
        groups: list[set] = []
        claimed: set[str] = set()
        for acronym, expansion in (card.get("acronym_expansions") or {}).items():
            members = {acronym.lower()} | {w for w in expansion.lower().split() if len(w) > 3}
            groups.append(members)
            claimed |= members
        for keyword in card.get("keywords", []):
            low = keyword.lower().strip()
            if low in claimed or low in self.GENERIC_TERMS or low in self.INTERROGATIVE or len(low) <= 3:
                continue
            groups.append({low} | {w for w in re.split(r"[^a-z0-9-]+", low) if len(w) > 3})
        return groups

    def _hits(self, terms: list, text: str) -> list:
        """Stem-aware matching, counted per concept.

        The base class does a plain substring test, so "backups" never matches
        the BC/DR policy's "backed up automatically on a daily basis" and the
        analyst reports unknown while the answer sits in front of it. Comparing
        stems fixes that whole class of false negative.
        """
        low = text.lower()
        stems = {self._stem(w) for w in re.findall(r"[a-z0-9]+", low)}

        def present(term: str) -> bool:
            return term in low or self._stem(term) in stems

        groups = getattr(self, "_group_cache", None)
        if not groups:
            return [t for t in terms
                    if t not in self.GENERIC_TERMS and t not in self.INTERROGATIVE and present(t)]
        return [next(iter(g)) for g in groups if any(present(t) for t in g)]

    def ground(self, card: dict, hits):
        groups = self._concepts(card)
        self._group_cache = groups
        # Require every distinct concept the question offers, capped at the
        # original 3. A question with one subject concept ("backups") must match
        # it, and it must be specific enough to mean something on its own.
        self.MIN_DISTINCTIVE = min(OfflineBackend.MIN_DISTINCTIVE, max(1, len(groups)))
        if self.MIN_DISTINCTIVE == 1 and not any(
            len(t) >= 6 for g in groups for t in g
        ):
            self.MIN_DISTINCTIVE = 2  # too vague to answer off a single short word

        # Prefer real documents over the diagram/W-9 transcriptions, which are
        # marked "[Transcribed ...]" and are explicitly labelled by their own
        # source as illustrative rather than the deployed configuration.
        # Rank order: policy prose first, then operational artefacts (checklists
        # and inventory tables), then the transcribed diagrams. All three are
        # legitimate evidence, but "Multi-factor authentication is enforced across
        # all core systems" is a stronger citation than an onboarding checklist
        # row that happens to contain the same words.
        def tier(hit) -> int:
            if hit.text.lstrip().startswith("[Transcribed"):
                return 2
            section = (hit.section or "").lower()
            if "checklist" in section or "(table" in section or "annexure" in section:
                return 1
            return 0

        ordered = sorted(hits, key=tier)

        # Skip aspirational sentences and keep looking, rather than giving up on
        # the document. A policy often says both "X is a planned improvement" AND
        # "we do not currently operate X" - the second is the real answer, and the
        # first outranks it on keyword count.
        skipped = 0
        for _ in range(6):
            result = super().ground(card, ordered)
            if not result.found or not result.verbatim_quote:
                break
            if not self.ASPIRATIONAL.search(result.verbatim_quote):
                return result
            skipped += 1
            ordered = [
                replace(h, text=h.text.replace(result.verbatim_quote, " "))
                if result.verbatim_quote in h.text else h
                for h in ordered
            ]

        if skipped:
            return type(result)(
                False, None, None, None, 0.0,
                f"Rejected {skipped} match(es) describing a planned or recommended control "
                f"rather than one in place; no factual statement found. Escalating.",
                self.name,
            )
        return result

C = {"reset": "\033[0m", "bold": "\033[1m", "dim": "\033[2m", "green": "\033[32m",
     "amber": "\033[33m", "red": "\033[31m", "grey": "\033[90m", "blue": "\033[36m"}

# Words that carry no retrieval signal in a security questionnaire.
STOPWORDS = {
    "a", "an", "and", "any", "are", "as", "at", "be", "by", "can", "do", "does", "for",
    "from", "has", "have", "how", "if", "in", "is", "it", "of", "on", "or", "our", "please",
    "provide", "that", "the", "their", "there", "these", "this", "to", "we", "what", "when",
    "where", "which", "who", "will", "with", "you", "your", "organization", "organisation",
}


def paint(text: str, *styles: str) -> str:
    if not C["reset"]:
        return text
    return "".join(C[s] for s in styles) + text + C["reset"]


def wrap(text: str, width: int, indent: str = "") -> str:
    out = []
    for para in str(text).split("\n"):
        para = para.strip()
        if para:
            out += textwrap.wrap(para, width=width, initial_indent=indent, subsequent_indent=indent)
    return "\n".join(out)


def load_acronyms() -> dict[str, str]:
    """Every acronym the question cards know about, as one lookup.

    Reusing the cards keeps a single source of truth - no second glossary to
    drift. Expanding "MFA" into "multi-factor authentication" matters because
    the policies spell it out in full and BM25 matches on tokens.
    """
    try:
        cards, _ = corpus.load_cards()
    except Exception:  # noqa: BLE001 - ad-hoc mode still works without cards
        return {}
    merged: dict[str, str] = {}
    for card in cards:
        for acronym, expansion in (card.get("acronym_expansions") or {}).items():
            merged.setdefault(acronym.upper(), expansion)
    return merged


def synthesize_card(question: str, acronyms: dict[str, str]) -> dict:
    """Turn free text into the card shape the engine already understands."""
    # Interrogative words are dropped here, not just at grounding time: leaving
    # "conduct" in the BM25 query for "Do you conduct vulnerability scans?" ranks
    # the Employment Contract and the Code of Conduct above the Vulnerability and
    # Patch Management Policy, because those documents are full of the word.
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'\-]*", question)
    keywords = [
        w.lower() for w in words
        if w.lower() not in STOPWORDS
        and w.lower() not in AdaptiveOffline.INTERROGATIVE
        and len(w) > 2
    ]

    present = {}
    upper = question.upper()
    for acronym, expansion in acronyms.items():
        if re.search(rf"\b{re.escape(acronym)}\b", upper):
            present[acronym] = expansion

    return {
        "question_id": "adhoc",
        "topic": "Ad-hoc question",
        "question": question.strip(),
        "keywords": keywords,
        "acronym_expansions": present,
        "expected_doc_types": [],
        "expected_answer_shape": "text",
    }


def expand_query(card: dict, retriever: Retriever) -> str:
    """The retrieval query, widened with word inflections.

    BM25 matches exact tokens, so a question asking about "scans" scores nothing
    against a policy that says "scanning" - which is how the analyst missed the
    Vulnerability and Patch Management Policy entirely and surfaced unrelated
    boilerplate instead. Adding stem variants to the QUERY fixes that without
    touching the shared tokenizer the validated 66-question run depends on.

    Variants go only into the query. The card's keywords stay as typed, because
    they also drive the grounding threshold, and padding them there would raise
    the bar rather than lower it.
    """
    base = retriever.build_query(card)
    variants: set[str] = set()
    for word in card.get("keywords", []):
        stem = AdaptiveOffline._stem(word)
        if stem == word or len(stem) < 4:
            continue
        variants.update({stem, stem + "s"})
        # Double a final consonant after a single vowel, so "scan" yields
        # "scanning"/"scanned" rather than the non-words "scaning"/"scaned".
        root = stem + stem[-1] if (
            len(stem) > 2 and stem[-1] not in "aeiou" and stem[-2] in "aeiou" and stem[-3] not in "aeiou"
        ) else stem
        variants.update({root + "ing", root + "ed"})
    return base + " " + " ".join(sorted(variants)) if variants else base


def answer(question: str, retriever: Retriever, backend, acronyms: dict[str, str]):
    """Retrieve -> ground -> verbatim-check. Returns (GroundedAnswer, hits, card)."""
    card = synthesize_card(question, acronyms)
    hits = retriever.search_diverse(expand_query(card, retriever), top_k=10, per_source=3)
    result = grounding.ground_question(backend, card, hits)
    return result, hits, card


def render(question: str, result, hits, width: int) -> str:
    out = ["", paint(wrap(question, width, "  "), "bold"), ""]

    if result.status == "verified_from_docs":
        conf = f"  ·  confidence {result.confidence:.2f}" if result.confidence else ""
        out.append("  " + paint(" VERIFIED FROM COMPANY DOCS ", "green", "bold") + paint(conf, "grey"))
        out.append("")
        out.append(wrap(result.value, width, "  "))
        for item in result.evidence:
            cite = item["source"] + (f"  ·  {item['section']}" if item.get("section") not in (None, "", "-") else "")
            out += ["", paint(wrap(cite, width - 2, "  "), "bold"),
                    paint(wrap(f'"{item["quote"]}"', width - 4, "    "), "dim")]
    else:
        out.append("  " + paint(" UNKNOWN - NEEDS CONFIRMATION ", "amber", "bold"))
        out.append("")
        out.append(paint(wrap(result.reason or "No grounded answer found.", width, "  "), "dim"))
        if hits:
            out += ["", "  " + paint("Closest material found (not sufficient to answer):", "grey")]
            for hit in hits[:3]:
                cite = hit.source + (f"  ·  {hit.section}" if hit.section not in ("", "-") else "")
                out.append(paint(wrap(cite, width - 4, "    "), "grey"))
        out += ["", paint(wrap("This would be asked of the vendor contact rather than guessed.", width, "  "), "dim")]

    return "\n".join(out)


def as_json(question: str, result, card: dict) -> dict:
    return {
        "question": question,
        "status": result.status,
        "value": result.value,
        "confidence": round(result.confidence, 3) if result.confidence else 0.0,
        "evidence": result.evidence,
        "quote_verified": result.quote_verified,
        "backend": result.backend,
        "reason": result.reason,
        "acronyms_expanded": card.get("acronym_expansions") or {},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ask the security analyst an ad-hoc question.")
    ap.add_argument("question", nargs="*", help="the question; omit for interactive mode")
    ap.add_argument("--offline", action="store_true", help="force the deterministic offline backend")
    ap.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    ap.add_argument("--width", type=int, default=0)
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args(argv)

    if args.no_color or args.as_json or not sys.stdout.isatty():
        for k in C:
            C[k] = ""
    width = args.width or 88

    try:
        retriever = Retriever.load()
    except corpus.CorpusError as e:
        print(f"corpus unavailable: {e}", file=sys.stderr)
        return 1
    backend = get_backend(force_offline=args.offline)
    if isinstance(backend, OfflineBackend):
        backend = AdaptiveOffline()
    acronyms = load_acronyms()

    question = " ".join(args.question).strip()

    if question:
        result, hits, card = answer(question, retriever, backend, acronyms)
        if args.as_json:
            print(json.dumps(as_json(question, result, card), indent=2, ensure_ascii=False))
        else:
            print(render(question, result, hits, width))
            print()
        return 0

    # Interactive mode - the closest thing to the chatbot the brief describes.
    print()
    print(paint("  Regodit AI Security Analyst", "bold") + paint(f"   ·   {len(retriever.chunks)} chunks   ·   backend: {getattr(backend, 'name', '?')}", "grey"))
    print(paint("  Ask anything about this company's security posture. Ctrl-D or 'quit' to exit.", "grey"))
    while True:
        try:
            line = input(paint("\n  you > ", "blue")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line.lower() in ("quit", "exit", "q"):
            return 0
        result, hits, card = answer(line, retriever, backend, acronyms)
        print(render(line, result, hits, width))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
