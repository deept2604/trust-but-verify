"""Conflict detection, cheapest-first.

Two detectors, both scoped to ONE question at a time — no corpus-wide diffing:

  1. doc_vs_user   — the user's answer contradicts a retrieved document fact.
                     Built first: it is the one that fires on demand in a demo.
  2. cross_source  — >=2 DIFFERENT documents bear on the question and their
                     claims are incompatible.

`conflict` is an internal, transient status (docs/profile_schema.md). It must
resolve to confirmed_by_user before export; resolve() is the only way out.
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Conflict:
    question_id: str
    kind: str                       # "doc_vs_user" | "cross_source"
    description: str
    claims: list[dict] = field(default_factory=list)
    backend: str = ""

    @property
    def sources(self) -> list[str]:
        return list(dict.fromkeys(c.get("source", "?") for c in self.claims))


def _distinct_sources(hits) -> int:
    return len({h.source for h in hits})


def cross_source(backend, card: dict, hits) -> Optional[Conflict]:
    """Only worth an LLM call when at least two documents actually bear on it."""
    if _distinct_sources(hits) < 2:
        return None
    result = backend.compare(card, hits)
    if result.compatible:
        return None
    return Conflict(card["question_id"], "cross_source", result.description,
                    result.claims, result.backend)


def doc_vs_user(backend, card: dict, user_answer: str, hits) -> Optional[Conflict]:
    if not hits or not user_answer:
        return None
    result = backend.compare_user(card, user_answer, hits)
    if result.compatible:
        return None
    return Conflict(card["question_id"], "doc_vs_user", result.description,
                    result.claims, result.backend)
