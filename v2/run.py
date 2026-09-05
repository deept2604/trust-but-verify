"""Answer all 66 questionnaire items from the claim graph, and export.

Two things this deliberately does NOT do:

  * It never overwrites state/profile.json. That file is v1's validated output
    and the current submission; v2 writes state/profile.v2.json alongside it.
  * It never invents an answer. A question whose property is contested is
    recorded as `conflict` and stays out of the export as "Unknown - needs
    confirmation", exactly as the frozen schema requires.

The export itself reuses agent/export_questionnaire.py. The workbook writer was
correct in v1 and the architecture change is upstream of it - rewriting it would
risk the one artefact that has to be right.
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from v2.answer import answer_question, best_per_value, now
from v2.store import ClaimStore

CARDS = REPO_ROOT / "seed" / "question_cards.json"
PROFILE_V2 = REPO_ROOT / "state" / "profile.v2.json"
EXPORT_V2 = REPO_ROOT / "output" / "Regodit_Questionnaire_Filled_v2.xlsx"


def reset_answers(store: ClaimStore) -> None:
    """Forget every answer and resolution, keeping the extracted claims.

    Needed to rehearse: once a conflict has been resolved the agent correctly
    stops re-asking, so without this a second run-through never shows the
    conflict that the whole demo is built around.
    """
    with store._lock:
        store.db.execute("DELETE FROM answers")
        store.db.execute("DELETE FROM answer_history")
        store.db.commit()


def run_all(store: ClaimStore, verbose: bool = True) -> dict:
    cards = json.loads(CARDS.read_text())
    facts: dict[str, dict] = {}
    counts: collections.Counter = collections.Counter()

    for card in cards:
        qid = card["question_id"]
        result = answer_question(store, card["question"], question_id=qid, card=card)

        status = result.status
        value = result.value
        evidence = [{"source": c.source, "section": c.section, "quote": c.quote}
                    for c in best_per_value(result.claims, 1)]

        if status == "conflict":
            # Internal, transient state. The exporter downgrades it to Unknown.
            fact = {"topic": card["topic"], "question": card["question"], "value": None,
                    "status": "conflict", "evidence": evidence,
                    "conflict": {"claims": [{"source": c.source, "quote": c.quote,
                                             "value": c.value}
                                            for c in best_per_value(result.claims, 1)],
                                 "resolution": None, "resolved_by": None},
                    "history": [], "asked_at": None, "confidence": None, "answered_by": None}
        elif status == "verified_from_docs":
            fact = {"topic": card["topic"], "question": card["question"],
                    "value": _render(value, result), "status": status, "evidence": evidence,
                    "conflict": None, "history": [], "asked_at": None,
                    "confidence": round(result.confidence, 3), "answered_by": None}
        elif status == "confirmed_by_user":
            fact = {"topic": card["topic"], "question": card["question"], "value": value,
                    "status": status, "evidence": evidence, "conflict": None,
                    "history": [], "asked_at": now(), "confidence": None,
                    "answered_by": result.answered_by}
        else:
            fact = {"topic": card["topic"], "question": card["question"], "value": None,
                    "status": "unknown", "evidence": evidence, "conflict": None,
                    "history": [], "asked_at": now(), "confidence": None, "answered_by": None}

        facts[qid] = fact
        counts[fact["status"]] += 1
        store.set_answer(qid, fact["value"], fact["status"],
                         confidence=fact["confidence"], answered_by=fact["answered_by"],
                         rationale=result.rationale, now=now())

    conflicts = [{"field": qid, "description": f"Sources disagree on {f['question'][:70]}",
                  "sources": sorted({e["source"] for e in f["evidence"]}), "resolved": False}
                 for qid, f in facts.items() if f["status"] == "conflict"]

    profile = {"facts": facts, "conflicts": conflicts}
    PROFILE_V2.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n")

    if verbose:
        print(f"Wrote {PROFILE_V2.relative_to(REPO_ROOT)}")
        for k, v in counts.most_common():
            print(f"  {k:22} {v}")
    return {"counts": dict(counts), "profile": PROFILE_V2}


def _render(value: str, result) -> str:
    """A claim value is a token; the questionnaire wants a sentence.

    The verbatim quote is what carries the evidence, so the rendered answer
    stays a plain restatement of the value plus the sentence it came from -
    never a paraphrase that could drift from the source.
    """
    pretty = str(value).replace("_", " ")
    quote = result.claims[0].quote if result.claims else ""
    return f"{pretty.capitalize()}. Per the company's documentation: \"{quote}\"" if quote else pretty.capitalize()


def export(profile: Path = PROFILE_V2, out: Path = EXPORT_V2) -> int:
    cmd = [sys.executable, str(REPO_ROOT / "agent" / "export_questionnaire.py"),
           "--profile", str(profile), "--out", str(out), "--no-trace"]
    return subprocess.call(cmd)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Answer all 66 from the claim graph and export.")
    ap.add_argument("--no-export", action="store_true")
    ap.add_argument("--reset", action="store_true",
                    help="forget all answers and resolutions first (rehearse from scratch)")
    a = ap.parse_args()
    _store = ClaimStore()
    if a.reset:
        reset_answers(_store)
        print("[reset] all answers and resolutions cleared\n")
    run_all(_store)
    if not a.no_export:
        print()
        raise SystemExit(export())
