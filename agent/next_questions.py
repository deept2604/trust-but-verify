"""What to chase next: the unanswered questions, ranked by what they cost you.

"10 unknown" is not actionable. A vendor-risk reviewer does not work down a
questionnaire in numeric order - they close the answers that block the deal or
carry the most risk first, and they want to know where to look.

Each open question gets:

  RISK    1-5 from the topic. An open Data Security or Incident Response answer
          matters more to an enterprise reviewer than an open Physical Security
          one, and this is the whole basis of the ordering.
  ROUTE   how it can actually be closed:
            docs      the corpus should answer it - retrieval already found
                      near material, so someone just has to read and confirm
            ask       no company document can answer it; it is about THIS
                      engagement, so it has to go to the vendor contact
            blocked   the questionnaire itself is broken for this row
  GATING  the answer decides whether a whole section even applies ("Will Client
          XYZ be using a web application provided by you?"). Cheap to answer and
          it can retire several other questions, so it is promoted.

Open conflicts outrank everything: an unresolved conflict is not merely missing,
it is a known contradiction that will export as "Unknown" and lose real content.

    python3 agent/next_questions.py
    python3 agent/next_questions.py --top 5
    python3 agent/next_questions.py --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_PROFILE = REPO_ROOT / "state" / "profile.json"
DEFAULT_CARDS = REPO_ROOT / "seed" / "question_cards.json"

# How much an open answer in this topic costs a vendor-risk reviewer.
TOPIC_RISK = {
    "Data Security": 5,
    "Incident Response": 5,
    "Asset Management": 5,            # identity and access control live here
    "Vulnerability Management": 5,
    "Business Continuity & Disaster Recovery": 4,
    "Privacy": 4,
    "Governance": 4,
    "Third-Party Risk Management": 4,
    "Web Application Security": 4,
    "Risk Assessment": 4,
    "Secure Coding": 4,
    "Network & Endpoint Security": 4,
    "Security Awareness & Training": 3,
    "Physical Security": 2,
}
DEFAULT_RISK = 3

# "Will you ...", "Will Client XYZ ..." - scope questions that gate a section.
GATING = re.compile(r"^\s*will\s+(you|client|your)\b", re.I)

C = {"reset": "\033[0m", "bold": "\033[1m", "dim": "\033[2m", "red": "\033[31m",
     "amber": "\033[33m", "green": "\033[32m", "grey": "\033[90m", "blue": "\033[36m"}
RISK_COLOR = {5: "red", 4: "amber", 3: "amber", 2: "grey", 1: "grey"}


def paint(text: str, *styles: str) -> str:
    return "".join(C[s] for s in styles) + text + C["reset"] if C["reset"] else text


def rank(profile: dict, cards: dict, retriever=None) -> list[dict]:
    facts = profile.get("facts") or {}
    open_conflicts = {
        str(row.get("field")) for row in profile.get("conflicts") or []
        if isinstance(row, dict) and not row.get("resolved")
    }

    rows = []
    for qid, fact in facts.items():
        status = fact.get("status")
        if status not in ("unknown", "conflict") and qid not in open_conflicts:
            continue

        card = cards.get(qid, {})
        topic = fact.get("topic") or card.get("topic") or ""
        question = (fact.get("question") or "").strip()
        risk = TOPIC_RISK.get(topic, DEFAULT_RISK)

        conflicted = status == "conflict" or qid in open_conflicts
        # A question row with no text is a defect in the supplied workbook, not
        # something the vendor can answer.
        blocked = not question or question == f"{qid}.0"
        gating = bool(GATING.match(question))
        expects_docs = bool(card.get("expected_doc_types"))

        if conflicted:
            route, why = "conflict", "sources disagree; will export as Unknown until resolved"
        elif blocked:
            route, why = "blocked", "the questionnaire has no question text for this row"
        elif expects_docs:
            route, why = "docs", "the corpus should answer this - confirm and record"
        else:
            route, why = "ask", "no document can answer this; it is about this engagement"

        # For anything the corpus should be able to answer, run the ad-hoc pass
        # and offer a CANDIDATE for a human to confirm. The strict questionnaire
        # pass already declined these, so nothing here is auto-recorded - it is a
        # lead ("read this and confirm"), which is what makes the list actionable
        # rather than just sorted. A top-1 BM25 hit was tried first and was
        # actively misleading: it pointed "vulnerability scan cadence" at the
        # Employment Contract, which merely uses the word "conduct" a lot.
        where, candidate = "", ""
        if retriever is not None and route == "docs" and question:
            try:
                from agent import ask as adhoc
                result, hits, _ = adhoc.answer(question, retriever, adhoc.AdaptiveOffline(), {})
                if result.status == "verified_from_docs" and result.evidence:
                    item = result.evidence[0]
                    where = item["source"] + (f" · {item['section']}" if item.get("section") not in (None, "", "-") else "")
                    candidate = result.value or ""
                # No candidate: deliberately do NOT fall back to the top BM25
                # hit. It is noise - it offered the Employment Contract as the
                # place to look for wireless network monitoring - and a
                # confidently wrong pointer wastes more time than no pointer.
            except Exception:  # noqa: BLE001 - a hint is optional, never fatal
                where, candidate = "", ""

        score = risk * 10
        if conflicted:
            score += 100          # a known contradiction outranks a plain gap
        if gating:
            score += 6            # cheap, and can retire other questions
        if route == "docs":
            score += 3            # closable without bothering anyone
        if candidate:
            score += 4            # a draft answer is already waiting
        if blocked:
            score -= 20           # nobody can act on it until the sheet is fixed

        rows.append({
            "question_id": qid, "topic": topic, "question": question,
            "risk": risk, "route": route, "why": why, "gating": gating,
            "where_to_look": where, "candidate_answer": candidate, "score": score,
            "shape": card.get("expected_answer_shape") or "text",
        })

    rows.sort(key=lambda r: (-r["score"], int(r["question_id"]) if r["question_id"].isdigit() else 999))
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Rank the unanswered questions by what they cost.")
    ap.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    ap.add_argument("--cards", type=Path, default=DEFAULT_CARDS)
    ap.add_argument("--top", type=int, default=0, help="show only the top N")
    ap.add_argument("--json", dest="as_json", action="store_true")
    ap.add_argument("--no-hints", action="store_true", help="skip the 'where to look' retrieval pass")
    ap.add_argument("--no-color", action="store_true")
    args = ap.parse_args(argv)

    if args.no_color or args.as_json or not sys.stdout.isatty():
        for k in C:
            C[k] = ""

    if not args.profile.exists():
        print(f"no profile at {args.profile}", file=sys.stderr)
        return 1
    profile = json.loads(args.profile.read_text())
    cards = {c["question_id"]: c for c in json.loads(args.cards.read_text())} if args.cards.exists() else {}

    retriever = None
    if not args.no_hints:
        try:
            from agent.retriever import Retriever
            retriever = Retriever.load()
        except Exception as e:  # noqa: BLE001
            print(f"[next] retrieval hints unavailable ({e}); continuing without them", file=sys.stderr)

    rows = rank(profile, cards, retriever)
    if args.top:
        rows = rows[: args.top]

    if args.as_json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0

    total = len(profile.get("facts") or {})
    answered = sum(1 for f in (profile.get("facts") or {}).values()
                   if f.get("status") in ("verified_from_docs", "confirmed_by_user"))
    print()
    print(paint(f"  {answered}/{total} answered", "bold") + paint(f"   ·   {len(rows)} still open, most costly first", "grey"))
    if not rows:
        print(paint("\n  Nothing open. The questionnaire is complete.\n", "green"))
        return 0

    for i, row in enumerate(rows, start=1):
        colour = "red" if row["route"] == "conflict" else RISK_COLOR.get(row["risk"], "grey")
        head = f"  {i:>2}.  " + paint(f"Q{row['question_id']}", "bold")
        head += paint(f"  risk {row['risk']}/5", colour)
        head += paint(f"  ·  {row['route']}", colour if row["route"] in ("conflict", "blocked") else "grey")
        if row["gating"]:
            head += paint("  ·  gates a section", "blue")
        print("\n" + head)
        print(paint(f"      {row['topic']}", "grey"))
        for line in textwrap.wrap(row["question"] or "(no question text in the workbook)", 84,
                                  initial_indent="      ", subsequent_indent="      "):
            print(line)
        print(paint(f"      → {row['why']}", "dim"))
        if row.get("candidate_answer"):
            print(paint("      → candidate answer, needs confirmation:", "green"))
            for line in textwrap.wrap(row["candidate_answer"], 78,
                                      initial_indent="          ", subsequent_indent="          "):
                print(paint(line, "dim"))
            print(paint(f"          source: {row['where_to_look']}", "dim"))
        elif row["route"] == "docs":
            print(paint("      → no candidate found in the corpus; expect to ask the vendor contact", "dim"))
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
