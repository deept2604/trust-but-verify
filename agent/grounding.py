"""Retrieve -> ground -> VERIFY THE QUOTE -> decide status.

The quote check is the anti-hallucination gate: a model answer whose quote is
not literally present in a retrieved chunk is discarded, not repaired. We
normalise whitespace and the unicode punctuation that Word documents are full
of (curly quotes, en/em dashes, non-breaking spaces) because those are lossless
transport differences, not fabrication. Everything else must match.
"""
import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

# Below this, we do not auto-fill from documents — we ask the human instead.
CONFIDENCE_THRESHOLD = 0.60

_PUNCT = {
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "–": "-", "—": "-", " ": " ", "…": "...",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    for bad, good in _PUNCT.items():
        text = text.replace(bad, good)
    return re.sub(r"\s+", " ", text).strip().lower()


def quote_is_grounded(quote: str, hits) -> tuple[bool, Optional[object]]:
    """True iff `quote` appears verbatim in one of the retrieved chunks."""
    if not quote or not quote.strip():
        return False, None
    needle = normalize(quote)
    if len(needle) < 15:  # too short to be meaningful evidence
        return False, None
    for hit in hits:
        if needle in normalize(hit.text):
            return True, hit
    return False, None


@dataclass
class GroundedAnswer:
    status: str                 # verified_from_docs | unknown
    value: Optional[str]
    evidence: list[dict]
    confidence: float
    backend: str
    reason: str
    quote_verified: bool = False


def ground_question(backend, card: dict, hits) -> GroundedAnswer:
    if not hits:
        return GroundedAnswer("unknown", None, [], 0.0, getattr(backend, "name", "?"),
                              "No chunks retrieved for this question.")

    result = backend.ground(card, hits)

    if not result.found:
        return GroundedAnswer("unknown", None, [], result.confidence, result.backend,
                              result.reasoning or "Model reported NOT_FOUND.")

    verified, hit = quote_is_grounded(result.verbatim_quote, hits)
    if not verified:
        # Hallucinated or paraphrased quote — discard the whole answer.
        return GroundedAnswer(
            "unknown", None, [], result.confidence, result.backend,
            "QUOTE CHECK FAILED: returned quote is not verbatim in any retrieved "
            "chunk; answer discarded and escalated to the user.",
            quote_verified=False,
        )

    if result.source and result.source != hit.source:
        # Quote is real but attributed to the wrong file — don't cite a lie.
        return GroundedAnswer(
            "unknown", None, [], result.confidence, result.backend,
            f"SOURCE MISMATCH: quote is from {hit.source} but was attributed to "
            f"{result.source}; escalated to the user.",
            quote_verified=True,
        )

    if result.confidence < CONFIDENCE_THRESHOLD:
        return GroundedAnswer(
            "unknown", None,
            [{"source": hit.source, "section": hit.section, "quote": result.verbatim_quote}],
            result.confidence, result.backend,
            f"Confidence {result.confidence:.2f} below threshold "
            f"{CONFIDENCE_THRESHOLD}; asking the user.",
            quote_verified=True,
        )

    return GroundedAnswer(
        "verified_from_docs", result.answer,
        [{"source": hit.source, "section": hit.section, "quote": result.verbatim_quote}],
        result.confidence, result.backend, result.reasoning, quote_verified=True,
    )
