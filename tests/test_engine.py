"""Verification for Track B. Run: ./.venv/bin/python tests/test_engine.py"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from datetime import date

from agent import (conflicts, corpus, findings, grounding, llm,
                   profile_store as store, shapes)
from agent.retriever import Retriever

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class FakeHit:
    def __init__(self, source, section, text):
        self.source, self.section, self.text, self.score = source, section, text, 1.0


def test_quote_verification():
    print("\n[quote verification — the anti-hallucination gate]")
    hits = [FakeHit("policy.docx", "4. Encryption",
                    "All customer data is encrypted at rest using AES-256 managed keys.")]
    card = {"question_id": "20", "topic": "Data Security",
            "question": "Do you require data-at-rest encryption?",
            "expected_answer_shape": "bool", "keywords": ["encryption", "rest", "data"]}

    class Hallucinating:
        name = "test-hallucinator"
        def ground(self, card, hits):
            return llm.Grounding(True, "Yes, AES-512 everywhere.",
                                 "All customer data is encrypted at rest using AES-512 hardware keys.",
                                 "policy.docx", 0.97, "fabricated", self.name)

    result = grounding.ground_question(Hallucinating(), card, hits)
    check("fabricated quote is downgraded to unknown", result.status == "unknown", result.status)
    check("fabricated answer is discarded", result.value is None)
    check("failure reason names the quote check", "QUOTE CHECK FAILED" in result.reason)

    class Misattributing:
        name = "test-misattributor"
        def ground(self, card, hits):
            return llm.Grounding(True, "Yes.",
                                 "All customer data is encrypted at rest using AES-256 managed keys.",
                                 "some_other_file.docx", 0.95, "wrong source", self.name)

    result = grounding.ground_question(Misattributing(), card, hits)
    check("real quote attributed to wrong file is rejected", result.status == "unknown")
    check("failure reason names the source mismatch", "SOURCE MISMATCH" in result.reason)

    class Honest:
        name = "test-honest"
        def ground(self, card, hits):
            return llm.Grounding(True, "Yes, AES-256 at rest.",
                                 "All customer data is encrypted at rest using AES-256 managed keys.",
                                 "policy.docx", 0.93, "grounded", self.name)

    result = grounding.ground_question(Honest(), card, hits)
    check("verbatim quote is accepted", result.status == "verified_from_docs", result.reason)
    check("evidence carries source+section+quote",
          result.evidence and set(result.evidence[0]) == {"source", "section", "quote"})

    result = grounding.ground_question(Honest(), card, [])
    check("no retrieved chunks -> unknown, never a guess", result.status == "unknown")


def test_shapes():
    print("\n[answer shape -> follow-up]")
    check("vague bool rejected", not shapes.validate("bool", "probably")[0])
    check("clean bool accepted", shapes.validate("bool", "Yes, via Okta")[0])
    check("vague cadence rejected", not shapes.validate("enum", "regularly")[0])
    check("real cadence accepted", shapes.validate("enum", "quarterly")[0])
    check("number needs a unit", not shapes.validate("number+unit", "fast")[0])
    check("number+unit accepted", shapes.validate("number+unit", "within 30 days")[0])
    check("follow-up text is returned", bool(shapes.validate("enum", "regularly")[1]))


def test_profile_schema():
    print("\n[profile.json frozen schema]")
    p = store.empty()
    card = {"question_id": "41", "topic": "BC/DR", "question": "DR process?"}
    store.set_fact(p, card, "zonal", store.VERIFIED, [{"source": "a", "section": "b", "quote": "c"}])
    fact = p["facts"]["41"]
    check("fact has every contract key",
          set(fact) == {"topic", "question", "value", "status", "evidence",
                        "conflict", "history", "asked_at",
                        "confidence", "answered_by"}, sorted(fact))
    store.set_fact(p, card, "corrected", store.CONFIRMED, asked=True)
    check("correction pushes prior version to history", len(p["facts"]["41"]["history"]) == 1)
    check("correction updates value", p["facts"]["41"]["value"] == "corrected")
    try:
        store.set_fact(p, card, "x", "bogus_status"); ok = False
    except ValueError:
        ok = True
    check("invalid status rejected", ok)

    # confidence / answered_by, on a fresh profile so the history count above stays clean
    q = store.empty()
    ev = [{"source": "a", "section": "b", "quote": "c"}]
    check("confidence recorded on a verified fact",
          store.set_fact(q, card, "zonal", store.VERIFIED, ev, confidence=0.82)["confidence"] == 0.82)
    check("confidence is null for a user answer",
          store.set_fact(q, card, "yes", store.CONFIRMED, asked=True, confidence=0.9)["confidence"] is None)
    check("answered_by recorded for a user answer",
          store.set_fact(q, card, "yes", store.CONFIRMED, asked=True,
                         answered_by="Jane Doe, IT Manager")["answered_by"] == "Jane Doe, IT Manager")
    check("answered_by is null for a doc-derived fact",
          store.set_fact(q, card, "zonal", store.VERIFIED, ev,
                         answered_by="Jane Doe")["answered_by"] is None)

    p2 = store.empty()
    store.set_fact(p2, card, None, store.CONFLICT,
                   conflict={"claims": [], "resolution": None, "resolved_by": None})
    check("conflict status is settable", p2["facts"]["41"]["status"] == "conflict")
    store.resolve_conflict(p2, "41", "single region", "user picked policy")
    check("conflict resolves to confirmed_by_user",
          p2["facts"]["41"]["status"] == store.CONFIRMED)
    check("conflict audit trail retained",
          p2["facts"]["41"]["conflict"]["resolved_by"] == "user")
    check("no raw 'conflict' status survives resolution",
          all(f["status"] != "conflict" for f in p2["facts"].values()))


def test_conflicts_on_real_docs():
    print("\n[conflict detection against the real Regodit corpus]")
    r = Retriever.load()
    b = llm.OfflineBackend()
    cards = {c["question_id"]: c for c in corpus.load_cards()[0]}
    fired = {}
    for qid, card in cards.items():
        hits = r.search_for_conflicts(card, top_k=10)
        c = conflicts.cross_source(b, card, hits)
        if c:
            fired[qid] = c
    check("Q41 DR geo-redundancy conflict fires", "41" in fired)
    check("Q61 NIST/password conflict fires", "61" in fired)
    check("false-positive rate stays low (<=3 of 66)", len(fired) <= 3, f"{len(fired)} fired")

    # doc vs user: the demo-on-demand detector
    card = cards["20"]
    hits = r.search_for_conflicts(card, top_k=10)
    c = conflicts.doc_vs_user(b, card, "No, we don't encrypt data at rest.", hits)
    check("user contradicting the docs is caught", c is not None,
          "no conflict raised for a flat contradiction")
    if c:
        check("doc-vs-user conflict cites the user and a document",
              {cl["source"] for cl in c.claims} >= {"user"})
    c_ok = conflicts.doc_vs_user(b, card, "Yes, AES-256 at rest.", hits)
    check("agreeing user answer raises no conflict", c_ok is None)


def test_findings_table():
    print("\n[findings table -> structured conflict]")
    chunks, _ = corpus.load_chunks()
    a = findings.extract(chunks)
    cards = {c["question_id"]: c for c in corpus.load_cards()[0]}

    check("all 20 VAPT findings parsed", len(a.findings) == 20, f"{len(a.findings)}")
    check("every finding read as Open", len(a.open_findings) == 20, f"{len(a.open_findings)}")
    worst = a.worst_open()
    check("worst open finding is the CVSS 8.1 auth gap",
          worst is not None and worst.cvss == 8.1 and worst.severity.lower() == "high",
          f"{worst}")
    check("remediation SLAs parsed from the policy, not hardcoded",
          a.slas.get("critical") == 7 and a.slas.get("high") == 30
          and a.slas.get("medium") == 90 and a.slas.get("low") is None, f"{a.slas}")
    check("VAPT report delivery date parsed",
          a.report_date_for("VAPT Report 01.docx") == date(2025, 11, 5),
          f"{a.report_date_for('VAPT Report 01.docx')}")

    c = conflicts.findings_status(cards["66"], a)
    check("Q66 findings conflict fires", c is not None)
    if c:
        check("conflict cites the VAPT row, the policy SLA and the SOC 2 opinion",
              len(c.sources) >= 3, f"{c.sources}")
        check("description states the open count", "20 of 20" in c.description)
        check("description states the breached SLA", "within 30 days" in c.description)
        check("quoted VAPT evidence is the verbatim table row",
              any(cl["quote"].startswith("1 | Missing Authentication") for cl in c.claims))
        check("detector needs no LLM", c.backend == "structured-findings-table")

    # It must stay narrow: a question about documented TIMELINES is not a
    # question about whether anything was actually fixed.
    check("Q40 (documented timelines) does not fire",
          conflicts.findings_status(cards["40"], a) is None)
    check("Q65 (do you pentest annually) does not fire",
          conflicts.findings_status(cards["65"], a) is None)
    fired = [q for q, card in cards.items() if conflicts.findings_status(card, a)]
    check("fires on Q66 only", fired == ["66"], f"{fired}")

    # Before the SLA elapses there is no breach, but the assurance contradiction
    # still stands — so the conflict must survive on that alone.
    early = conflicts.findings_status(cards["66"], a, today=date(2025, 11, 10))
    check("no false SLA breach 5 days after the report",
          early is not None and "past the remediation window" not in early.description,
          early.description[:90] if early else "no conflict at all")

    # Every claim quote must be verbatim in the corpus. A constructed summary
    # ("High: remediated within 30 days") reads fine but is not a citation, and
    # the profile validator rejects it as an ungrounded evidence quote.
    if c:
        corpus_text = "\n".join(ch["text"] for ch in chunks)
        ungrounded = [cl["source"] for cl in c.claims if cl["quote"] not in corpus_text]
        check("every claim quote is verbatim in the corpus", not ungrounded, f"{ungrounded}")
        check("every claim carries a real section",
              all(cl.get("section") and cl["section"] != "-" for cl in c.claims),
              f"{[cl.get('section') for cl in c.claims]}")

    empty = findings.Assessment()
    check("no findings parsed -> no conflict",
          conflicts.findings_status(cards["66"], empty) is None)


for fn in (test_quote_verification, test_shapes, test_profile_schema, test_conflicts_on_real_docs,
           test_findings_table):
    fn()
print(f"\n{'ALL PASS' if not FAILS else str(len(FAILS)) + ' FAILURES: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
