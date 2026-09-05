"""Answering: route a question to predicates, then read the claim graph.

There is no separate retrieval pass at answer time. Retrieval happened once,
during ingest, when prose became claims. Answering is a lookup plus a decision:

    contradiction present -> WITHHOLD, show both sides, escalate to a person
    a settled human answer -> use it, it outranks the documents
    one supported value    -> answer, cite the verbatim quote
    nothing                -> unknown, and say what was closest

The refusal cases are the product. A recommendation to implement a control is
not evidence the control exists, and a plan is not a fact - both are excluded
before anything is offered as an answer.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone

from v2.extract import PREDICATES
from v2.store import Claim, ClaimStore

COMPATIBLE = {p.name: p.compatible for p in PREDICATES}
BY_NAME = {p.name: p for p in PREDICATES}

STOP = {
    "a", "an", "and", "any", "are", "as", "at", "be", "by", "do", "does", "for", "from",
    "have", "has", "how", "if", "in", "is", "it", "of", "on", "or", "our", "please",
    "provide", "that", "the", "their", "there", "these", "this", "to", "we", "what",
    "when", "where", "which", "who", "will", "with", "you", "your", "organization",
    "organisation", "use", "used", "place", "conduct", "performed", "often",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Answer:
    status: str                       # verified_from_docs | confirmed_by_user | conflict | unknown
    value: str | None = None
    predicate: str | None = None
    claims: list[Claim] = field(default_factory=list)
    conflict_values: list[str] = field(default_factory=list)
    confidence: float = 0.0
    rationale: str = ""
    answered_by: str | None = None
    steps: list[dict] = field(default_factory=list)   # what the UI streams

    def to_json(self) -> dict:
        shown = best_per_value(self.claims) if self.status == "conflict" else self.claims[:3]
        return {
            "status": self.status, "value": self.value, "predicate": self.predicate,
            "confidence": round(self.confidence, 2), "rationale": self.rationale,
            "answered_by": self.answered_by, "conflict_values": self.conflict_values,
            "claims": [{
                "value": c.value, "quote": c.quote, "source": c.source,
                "section": c.section, "doc_type": c.doc_type,
                "confidence": c.confidence, "asserted_on": c.asserted_on,
                "aspirational": bool(c.aspirational),
            } for c in shown],
        }


def best_per_value(claims: list[Claim], limit_per_value: int = 1) -> list[Claim]:
    """One strongest claim per distinct value.

    A conflict is a disagreement between VALUES, so showing four cards - three
    of them the same SOC 2 sentence saying "remediated" - buries the actual
    two-sided disagreement in repetition.
    """
    grouped: dict[str, list[Claim]] = {}
    for c in sorted(claims, key=lambda c: -c.confidence):
        grouped.setdefault(c.value, []).append(c)
    out: list[Claim] = []
    for value in grouped:
        out.extend(grouped[value][:limit_per_value])
    return out


def tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9\-]+", text.lower()) if w not in STOP}


# A route is only trusted if the question contains one of a predicate's own
# phrases. Loose token overlap alone matched "formal Information Security
# Program" to training_frequency and "physical access to Client sites" to
# access_review_frequency - confident, cited, and wrong. Overlap now only breaks
# ties between predicates that already earned a phrase hit; everything else
# falls through to open retrieval.
PHRASE_HIT = 3.0


def route(question: str) -> list[tuple[str, float]]:
    """Which predicates could answer this? Phrase hits beat loose word overlap."""
    low = " " + question.lower() + " "
    qt = tokens(question)
    scored: list[tuple[str, float]] = []
    for pred in PREDICATES:
        score = 0.0
        for phrase in pred.asks:
            if phrase in low:
                score += 3.0 + 0.3 * len(phrase.split())
        overlap = qt & tokens(pred.name.replace("_", " ") + " " + pred.subject)
        score += 1.2 * len(overlap)
        if score:
            scored.append((pred.name, score))
    scored.sort(key=lambda x: -x[1])
    return [(p, sc) for p, sc in scored if sc >= PHRASE_HIT]


_FALLBACK = {"retriever": None, "backend": None}


def _fallback_answer(question: str, steps: list[dict], card: dict | None = None) -> Answer:
    """Open-vocabulary fallback: v1's retrieval + grounding pass.

    The claim graph only knows the predicates its extractor defines - 22 today.
    That is enough to generalise CONTRADICTION detection, which was the point,
    but it narrows ANSWER coverage: a question outside the vocabulary gets
    nothing, where v1's open-ended retrieval answered it. Measured on the real
    questionnaire that cost 7 answers (44 vs 51).

    So the graph answers what it knows, and anything else falls through to the
    v1 path, which is proven and carries the same verbatim quote check. When an
    LLM extractor with an open vocabulary is available this fallback should
    fire far less often; it is a floor, not the plan.
    """
    try:
        if _FALLBACK["retriever"] is None:
            from agent.llm import get_backend
            from agent.retriever import Retriever
            _FALLBACK["retriever"] = Retriever.load()
            _FALLBACK["backend"] = get_backend(force_offline=True)
        from agent import grounding as v1grounding
        from agent.ask import AdaptiveOffline, expand_query, synthesize_card

        retriever = _FALLBACK["retriever"]
        # Prefer the questionnaire's curated card when we have one: it carries
        # hand-written keywords and acronym expansions, and the grounding pass
        # is measurably stronger with them than with a card synthesised from
        # the question's own words.
        card = card or synthesize_card(question, {})
        hits = retriever.search_diverse(expand_query(card, retriever), top_k=10, per_source=3)
        result = v1grounding.ground_question(AdaptiveOffline(), card, hits)
    except Exception as e:  # noqa: BLE001 - the fallback must never break the answer path
        # This must NEVER look like a legitimate "the documents don't say".
        # Running under a Python without rank_bm25 silently turned a broken
        # dependency into 7 honest-looking unknowns, which is exactly the kind
        # of quiet wrongness this whole product exists to prevent.
        msg = (f"FALLBACK UNAVAILABLE ({type(e).__name__}: {e}). This is a broken "
               f"dependency, not an answer - run with ./venv/bin/python.")
        print("[answer] " + msg, file=sys.stderr)
        steps.append({"kind": "conflict", "text": msg})
        return Answer(status="unknown", rationale=msg, steps=steps)

    steps.append({"kind": "search", "text":
                  "No typed claim covers this - falling back to open retrieval over "
                  f"{len(hits)} passage(s)."})
    if result.status != "verified_from_docs" or not result.evidence:
        return Answer(status="unknown", rationale=result.reason or "Nothing grounded.",
                      steps=steps)

    item = result.evidence[0]
    claim = Claim(subject="", predicate="(open retrieval)", value=result.value or "",
                  quote=item["quote"], source=item["source"], section=item.get("section", ""),
                  confidence=result.confidence)
    steps.append({"kind": "ground", "text":
                  f"Grounded in {item['source']}; quote verified verbatim."})
    return Answer(status="verified_from_docs", value=result.value, predicate="(open retrieval)",
                  claims=[claim], confidence=result.confidence,
                  rationale="Answered by open retrieval; no typed claim existed for this.",
                  steps=steps)


def answer_question(store: ClaimStore, question: str, question_id: str | None = None,
                    card: dict | None = None) -> Answer:
    steps: list[dict] = []

    if question_id:
        settled = store.get_answer(question_id)
        # Only a HUMAN answer short-circuits. "Never ask the same question
        # twice" is about not pestering a person; a document-derived answer is
        # cheap and deterministic, so it is recomputed every time and arrives
        # with its citations attached. Short-circuiting those produced 44
        # answers marked "verified from docs" with no evidence at all - which
        # the v1 validator caught, and which is precisely the failure this
        # product exists to prevent.
        if settled and settled["status"] == "confirmed_by_user":
            steps.append({"kind": "memory", "text":
                          "A person already answered this — not asking again."})
            return Answer(status="confirmed_by_user", value=settled["value"],
                          confidence=settled["confidence"] or 0.0,
                          answered_by=settled["answered_by"],
                          rationale="Recalled from the profile; a person's answer stands.",
                          steps=steps)

    routed = route(question)
    steps.append({"kind": "route", "text":
                  ("Matched to " + ", ".join(p for p, _ in routed[:3])) if routed
                  else "No known property matches this question."})
    if not routed:
        return _fallback_answer(question, steps, card)

    # Check EVERY plausibly-matched property for a contradiction, not just the
    # top-scoring one. "What is the process for disaster recovery and backups?"
    # scores backup_frequency slightly above geo_redundancy, and answering
    # "daily" would quietly bury the fact that two documents disagree about
    # whether production is single- or multi-region. A question that touches a
    # contested property must not get a confident answer.
    best = routed[0][1]
    considered = [p for p, sc in routed if sc >= best * 0.5]
    contradictions = {c["predicate"]: c for c in store.contradictions(COMPATIBLE)}
    contested = [p for p in considered if p in contradictions]
    if contested:
        c = contradictions[contested[0]]

        # If a person already settled THIS disagreement, recall it instead of
        # re-litigating. Resolutions are keyed by predicate, not question id,
        # so the decision carries across every question that touches the same
        # contested property - and across ad-hoc questions, which have no id at
        # all. Without this the UI asked the same resolved conflict again the
        # moment you retyped the question, which is precisely the "never ask
        # the same thing twice" promise breaking in front of the user.
        settled = store.get_answer("conflict:" + c["predicate"])
        if settled and settled["status"] == "confirmed_by_user":
            steps.append({"kind": "memory", "text":
                          f"Sources disagree on '{c['predicate']}', but a person already "
                          f"settled this — reusing their answer."})
            return Answer(status="confirmed_by_user", value=settled["value"],
                          predicate=c["predicate"], claims=c["claims"],
                          conflict_values=c["values"],
                          answered_by=settled["answered_by"],
                          rationale="A person resolved this disagreement earlier. Both "
                                    "original quotes stay attached as the audit trail.",
                          steps=steps)

        steps.append({"kind": "search", "text":
                      f"Checked {len(considered)} related propert(y/ies): "
                      + ", ".join(considered) + "."})
        steps.append({"kind": "conflict", "text":
                      f"Sources disagree on '{c['predicate']}': {' vs '.join(c['values'])}. "
                      f"Withholding an answer."})
        return Answer(status="conflict", predicate=c["predicate"], claims=c["claims"],
                      conflict_values=c["values"],
                      rationale="Two documents make incompatible statements. "
                                "The agent will not choose between them.",
                      steps=steps)

    predicate = routed[0][0]
    claims = store.by_predicate(predicate)
    steps.append({"kind": "search", "text":
                  f"Read {len(claims)} claim(s) for '{predicate}' from "
                  f"{len({c.source for c in claims})} document(s)."})

    factual = [c for c in claims if not c.aspirational]
    if len(factual) < len(claims):
        steps.append({"kind": "filter", "text":
                      f"Set aside {len(claims) - len(factual)} statement(s) that propose or plan "
                      f"a control rather than attest to one."})

    if not factual:
        steps.append({"kind": "filter", "text":
                      "Only plans or recommendations here - not evidence a control exists."})
        return _fallback_answer(question, steps, card)

    by_value: dict[str, list[Claim]] = {}
    for c in factual:
        by_value.setdefault(c.value, []).append(c)
    best_value = max(by_value, key=lambda v: (len({c.source for c in by_value[v]}),
                                              max(c.confidence for c in by_value[v])))
    supporting = sorted(by_value[best_value], key=lambda c: -c.confidence)
    sources = {c.source for c in supporting}

    # Corroboration across independent documents raises confidence; a lone
    # mention stays where the extractor put it.
    confidence = min(0.99, max(c.confidence for c in supporting) + 0.05 * (len(sources) - 1))
    steps.append({"kind": "ground", "text":
                  f"'{best_value}' is stated in {len(sources)} document(s); "
                  f"citing the strongest."})

    return Answer(status="verified_from_docs", value=best_value, predicate=predicate,
                  claims=supporting[:4], confidence=confidence,
                  rationale=f"Supported by {len(supporting)} claim(s) across "
                            f"{len(sources)} document(s).", steps=steps)


def record_human_answer(store: ClaimStore, question_id: str, value: str,
                        answered_by: str | None = None) -> dict:
    """A person's answer outranks the documents, and the prior version is kept."""
    store.set_answer(question_id, value, "confirmed_by_user",
                     answered_by=answered_by, confidence=None,
                     rationale="Supplied by a person.", now=now())
    return {"ok": True, "question_id": question_id, "value": value}
