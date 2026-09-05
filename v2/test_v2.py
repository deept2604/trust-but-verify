"""Eval harness for v2. Asserts the properties the pitch actually claims.

Every number quoted about this system should be reproducible by running this.
Where a claim is weaker than it sounds, the test says so rather than skipping it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from v2.answer import COMPATIBLE, answer_question, route
from v2.extract import DeterministicExtractor, load_chunks
from v2.ingest import build
from v2.store import ClaimStore

PASS = FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f"  -> {detail}" if detail else ""))


def main() -> int:
    print("\n[build]")
    store = build(deterministic=True, verbose=False)
    chunks = load_chunks()
    claims = store.all_claims()
    check("claims extracted", len(claims) > 100, f"{len(claims)}")
    check("multiple predicates", len(store.predicates()) >= 15, f"{len(store.predicates())}")

    print("\n[grounding: every quote is real]")
    corpus = "\n".join(" ".join(c["text"].split()).lower() for c in chunks)
    bad = [c for c in claims if " ".join(c.quote.split()).lower() not in corpus]
    check("every claim quote is verbatim in the corpus", not bad,
          f"{len(bad)} not found")

    print("\n[negation: the failure that inverts meaning]")
    geo = [c for c in store.by_predicate("geo_redundancy")]
    inverted = [c for c in geo
                if c.value == "multi_region" and "does not" in c.quote.lower()]
    check("'does not operate a multi-region' is not stored as multi_region",
          not inverted, f"{len(inverted)} inverted")
    mss = [c for c in store.by_predicate("data_residency")
           if c.value == "outside_us" and "not process" in c.quote.lower()]
    check("a contractual prohibition is not stored as a claim of fact", not mss)

    print("\n[conflicts: precision matters more than recall here]")
    conflicts = store.contradictions(COMPATIBLE)
    preds = {c["predicate"] for c in conflicts}
    check("the SOC2-vs-VAPT findings conflict is found", "findings_status" in preds)
    check("the single- vs multi-region conflict is found", "geo_redundancy" in preds)
    check("no conflict is reported between a value and its own refinement",
          "encryption_at_rest" not in preds and "logging" not in preds)
    check("aspirational statements are excluded from conflicts",
          all(not cl.aspirational for c in conflicts for cl in c["claims"]))
    check("conflict count stays small (precision over recall)", len(conflicts) <= 4,
          f"{len(conflicts)}")

    print("\n[routing: a wrong confident answer is the worst outcome]")
    check("'formal Information Security Program' does not route to training",
          "training_frequency" not in [p for p, _ in
                                       route("Does your organization have a formal "
                                             "Information Security Program established?")])
    check("'physical access to Client sites' does not route to access reviews",
          "access_review_frequency" not in [p for p, _ in
                                            route("Do you require physical access to any "
                                                  "Client XYZ locations?")])

    print("\n[answers]")
    a = answer_question(store, "Have the findings from the most recent penetration "
                               "test been remediated?")
    check("a contested question is WITHHELD, not answered", a.status == "conflict", a.status)
    check("both sides of the conflict are shown", len(a.to_json()["claims"]) == 2)
    a2 = answer_question(store, "What is the process for disaster recovery and backups?")
    check("a question touching a contested property is also withheld",
          a2.status == "conflict", a2.status)
    a3 = answer_question(store, "What is your favourite colour?")
    check("an out-of-scope question is unknown, never invented", a3.status == "unknown")

    print("\n[memory]")
    # Isolate: build() clears claims but not answers, so a row left by an
    # earlier run made the history assertion below pass or fail depending on
    # whether the database was fresh. A test whose result depends on run order
    # is worse than no test.
    TEST_QID = "__selftest__"
    with store._lock:
        store.db.execute("DELETE FROM answers WHERE question_id=?", (TEST_QID,))
        store.db.execute("DELETE FROM answer_history WHERE question_id=?", (TEST_QID,))
        store.db.commit()
    store.set_answer(TEST_QID, "Single AWS region only", "confirmed_by_user",
                     answered_by="Tester", now="t1")
    a4 = answer_question(store, "anything", question_id=TEST_QID)
    check("a human answer is recalled, not re-asked", a4.status == "confirmed_by_user")
    check("the recall is attributed", a4.answered_by == "Tester")
    store.set_answer(TEST_QID, "Corrected answer", "confirmed_by_user",
                     answered_by="Tester", now="t2")
    check("a correction keeps the prior version", len(store.history(TEST_QID)) == 1,
          f"{len(store.history(TEST_QID))} history rows")

    print("\n[the 66-question profile, if it has been generated]")
    prof = REPO_ROOT / "state" / "profile.v2.json"
    if prof.exists():
        facts = json.loads(prof.read_text())["facts"]
        verified = [f for f in facts.values() if f["status"] == "verified_from_docs"]
        no_ev = [q for q, f in facts.items()
                 if f["status"] == "verified_from_docs" and not f["evidence"]]
        check("all 66 questions are present", len(facts) == 66, f"{len(facts)}")
        check("no answer claims to be verified without evidence", not no_ev,
              f"{len(no_ev)} without evidence")
        check("verified coverage is at least v1's 51", len(verified) >= 51,
              f"{len(verified)}")
    else:
        print("  SKIP  run ./venv/bin/python v2/run.py first")

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
