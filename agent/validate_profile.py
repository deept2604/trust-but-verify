"""Pre-demo QA: check state/profile.json against docs/profile_schema.md.

This is a safety check, not a feature. It answers one question - "is the profile
in a shape the exporter and the demo can trust?" - and says so loudly.

Three classes of finding:

  ERROR    breaks the contract in docs/profile_schema.md. The exporter may
           mis-handle it. Exit code 1.
  BLOCKER  schema-legal but wrong to demo on. The big one is a fact still
           sitting at status "conflict": the schema calls that an internal,
           transient state that must never be exported, so the exporter
           downgrades it to "Unknown - needs confirmation". A conflict left
           unresolved at demo time silently becomes an Unknown on stage.
           Exit code 1.
  WARNING  worth knowing, does not fail the run.

It also re-checks the product's central claim independently of the engine: every
evidence quote on a verified fact should appear verbatim in state/chunks.jsonl.
If a quote cannot be found in the corpus, the citation is not grounded.

Usage:
    python3 agent/validate_profile.py
    python3 agent/validate_profile.py --profile state/profile.json --quiet
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILE = REPO_ROOT / "state" / "profile.json"
DEFAULT_CHUNKS = REPO_ROOT / "state" / "chunks.jsonl"

VALID_STATUS = {"verified_from_docs", "confirmed_by_user", "conflict", "unknown"}
ANSWERED_STATUS = {"verified_from_docs", "confirmed_by_user"}
EVIDENCE_KEYS = {"source", "section", "quote"}
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")

GREEN, RED, YELLOW, DIM, BOLD, RESET = "\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[1m", "\033[0m"


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.blockers: list[str] = []
        self.warnings: list[str] = []

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def blocker(self, msg: str) -> None:
        self.blockers.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    @property
    def failed(self) -> bool:
        return bool(self.errors or self.blockers)


def norm(text: str) -> str:
    return " ".join(str(text).split()).lower()


def load_corpus_quotes(path: Path) -> str | None:
    """One normalised blob of all chunk text, for verbatim quote checking."""
    if not path.exists():
        return None
    parts = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parts.append(norm(json.loads(line).get("text", "")))
        except json.JSONDecodeError:
            continue
    return "\n".join(parts)


def check_evidence(qid: str, fact: dict, rep: Report, corpus: str | None) -> None:
    evidence = fact.get("evidence")
    if evidence is None:
        rep.error(f"Q{qid}: missing required key 'evidence'")
        return
    if not isinstance(evidence, list):
        rep.error(f"Q{qid}: 'evidence' must be a list, got {type(evidence).__name__}")
        return

    status = fact.get("status")
    if status == "verified_from_docs" and not evidence:
        rep.error(f"Q{qid}: status is verified_from_docs but evidence is empty - nothing to cite")

    for i, item in enumerate(evidence):
        where = f"Q{qid} evidence[{i}]"
        if not isinstance(item, dict):
            rep.error(f"{where}: must be an object, got {type(item).__name__}")
            continue
        missing = EVIDENCE_KEYS - set(item)
        if missing:
            rep.error(f"{where}: missing key(s) {sorted(missing)}")
        for key in EVIDENCE_KEYS & set(item):
            if item[key] is not None and not isinstance(item[key], str):
                rep.error(f"{where}: '{key}' must be a string")

        quote = item.get("quote")
        source = item.get("source")
        if isinstance(quote, str) and not quote.strip():
            rep.error(f"{where}: empty quote")
        if isinstance(source, str) and not source.strip():
            rep.error(f"{where}: empty source")

        section = item.get("section")
        if isinstance(section, str) and section.strip() in ("", "-", "n/a", "N/A"):
            rep.warn(
                f"{where}: section is {section.strip()!r} - the exporter writes this into the "
                f"questionnaire's evidence column, so the citation loses its location"
            )

        # The grounding claim, verified independently of the engine.
        if corpus is not None and isinstance(quote, str) and quote.strip():
            if norm(quote) not in corpus:
                rep.blocker(
                    f"{where}: quote is NOT found verbatim in state/chunks.jsonl - "
                    f"this citation is not grounded in the corpus"
                )


def check_conflict_object(qid: str, fact: dict, rep: Report) -> None:
    conflict = fact.get("conflict")
    if conflict in (None, {}):
        return
    if not isinstance(conflict, dict):
        rep.error(f"Q{qid}: 'conflict' must be an object or null")
        return

    claims = conflict.get("claims")
    if claims is not None:
        if not isinstance(claims, list):
            rep.error(f"Q{qid}: conflict.claims must be a list")
        else:
            for i, claim in enumerate(claims):
                if not isinstance(claim, dict):
                    rep.error(f"Q{qid}: conflict.claims[{i}] must be an object")
                    continue
                for key in ("source", "quote", "value"):
                    if key not in claim:
                        rep.warn(f"Q{qid}: conflict.claims[{i}] has no '{key}'")

    resolved_by = conflict.get("resolved_by")
    if resolved_by not in (None, "user"):
        rep.error(f"Q{qid}: conflict.resolved_by must be \"user\" or null, got {resolved_by!r}")

    resolution = conflict.get("resolution")
    if resolution is not None and not isinstance(resolution, str):
        rep.error(f"Q{qid}: conflict.resolution must be a string or null")

    # Contract: once resolved, status becomes confirmed_by_user and the conflict
    # object stays attached as the audit trail.
    if resolution and fact.get("status") == "conflict":
        rep.error(
            f"Q{qid}: has a conflict.resolution but status is still 'conflict' - "
            f"per the schema a resolved conflict becomes 'confirmed_by_user'"
        )
    if resolution and resolved_by is None:
        rep.warn(f"Q{qid}: conflict has a resolution but resolved_by is null")


def check_fact(qid: str, fact: dict, rep: Report, corpus: str | None) -> None:
    if not isinstance(fact, dict):
        rep.error(f"Q{qid}: fact must be an object, got {type(fact).__name__}")
        return

    for key in ("topic", "question", "value", "status"):
        if key not in fact:
            rep.error(f"Q{qid}: missing required key {key!r}")

    status = fact.get("status")
    if status not in VALID_STATUS:
        rep.error(f"Q{qid}: invalid status {status!r} - must be one of {sorted(VALID_STATUS)}")

    value = fact.get("value")
    if value is not None and not isinstance(value, str):
        rep.error(f"Q{qid}: 'value' must be a string or null, got {type(value).__name__}")

    if status in ANSWERED_STATUS and not (isinstance(value, str) and value.strip()):
        rep.error(f"Q{qid}: status is {status} but value is empty - the exporter will fall back to Unknown")

    if status == "unknown" and isinstance(value, str) and value.strip():
        rep.warn(f"Q{qid}: status is 'unknown' but a value is present - the value will not be exported")

    for key in ("topic", "question"):
        if key in fact and not isinstance(fact[key], str):
            rep.error(f"Q{qid}: {key!r} must be a string")

    history = fact.get("history")
    if history is not None and not isinstance(history, list):
        rep.error(f"Q{qid}: 'history' must be a list or null")

    asked_at = fact.get("asked_at")
    if asked_at is not None:
        if not isinstance(asked_at, str):
            rep.error(f"Q{qid}: 'asked_at' must be an ISO timestamp string or null")
        elif not ISO_RE.match(asked_at):
            rep.warn(f"Q{qid}: 'asked_at' does not look like an ISO timestamp: {asked_at!r}")

    confidence = fact.get("confidence")
    if confidence is not None:
        if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
            rep.error(f"Q{qid}: 'confidence' must be a number or null")
        elif not 0.0 <= float(confidence) <= 1.0:
            rep.error(f"Q{qid}: 'confidence' must be between 0 and 1, got {confidence}")
        elif status != "verified_from_docs":
            rep.warn(f"Q{qid}: 'confidence' set on a {status} fact - the schema says it is only "
                     f"meaningful for verified_from_docs")
    elif status == "verified_from_docs":
        rep.warn(f"Q{qid}: verified from docs but no confidence recorded")

    answered_by = fact.get("answered_by")
    if answered_by is not None and not isinstance(answered_by, str):
        rep.error(f"Q{qid}: 'answered_by' must be a string or null")
    elif answered_by and status not in ("confirmed_by_user", "conflict"):
        rep.warn(f"Q{qid}: 'answered_by' set on a {status} fact - only user-supplied answers have one")

    check_evidence(qid, fact, rep, corpus)
    check_conflict_object(qid, fact, rep)


def validate(profile: dict, corpus: str | None) -> tuple[Report, dict]:
    rep = Report()

    facts = profile.get("facts")
    if not isinstance(facts, dict):
        rep.error("top level: 'facts' is missing or is not an object")
        return rep, {}

    conflicts = profile.get("conflicts")
    if conflicts is None:
        rep.warn("top level: no 'conflicts' array")
        conflicts = []
    elif not isinstance(conflicts, list):
        rep.error("top level: 'conflicts' must be a list")
        conflicts = []

    counts: dict[str, int] = {}
    for qid in sorted(facts, key=lambda k: (not k.isdigit(), int(k) if k.isdigit() else k)):
        if not qid.isdigit():
            rep.error(f"question_id {qid!r} is not a numeric string - the schema requires \"1\"-\"66\"")
        elif not 1 <= int(qid) <= 66:
            rep.warn(f"question_id {qid!r} is outside the 1-66 range in the questionnaire")
        fact = facts[qid]
        check_fact(qid, fact, rep, corpus)
        if isinstance(fact, dict):
            counts[str(fact.get("status"))] = counts.get(str(fact.get("status")), 0) + 1

    # conflicts array cross-check
    listed = {str(c.get("field")) for c in conflicts if isinstance(c, dict)}
    for i, entry in enumerate(conflicts):
        if not isinstance(entry, dict):
            rep.error(f"conflicts[{i}]: must be an object")
            continue
        for key in ("field", "description", "sources", "resolved"):
            if key not in entry:
                rep.error(f"conflicts[{i}]: missing key {key!r}")
        if "sources" in entry and not isinstance(entry["sources"], list):
            rep.error(f"conflicts[{i}]: 'sources' must be a list")
        field = str(entry.get("field"))
        if field not in facts:
            rep.error(f"conflicts[{i}]: field {field!r} has no matching fact")

    flagged = {q for q, f in facts.items() if isinstance(f, dict) and f.get("status") == "conflict"}
    for qid in sorted(flagged - listed, key=int):
        rep.warn(f"Q{qid}: status is 'conflict' but it is not listed in the top-level conflicts array")
    for qid in sorted(listed - flagged):
        entry = next((c for c in conflicts if str(c.get("field")) == qid), {})
        if not entry.get("resolved"):
            rep.warn(f"Q{qid}: listed as an unresolved conflict but the fact's status is not 'conflict'")

    # The demo blocker.
    for qid in sorted(flagged, key=int):
        rep.blocker(
            f"Q{qid}: still at status 'conflict'. The schema forbids exporting that, so the "
            f"exporter will downgrade it to 'Unknown - needs confirmation'. Resolve it before the demo."
        )

    return rep, counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate state/profile.json against the frozen schema.")
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--chunks", type=Path, default=DEFAULT_CHUNKS, help="corpus used for verbatim quote checking")
    parser.add_argument("--no-color", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="only print the verdict line")
    args = parser.parse_args(argv)

    global GREEN, RED, YELLOW, DIM, BOLD, RESET
    if args.no_color or not sys.stdout.isatty():
        GREEN = RED = YELLOW = DIM = BOLD = RESET = ""

    if not args.profile.exists():
        print(f"{RED}FAIL{RESET}  no profile at {args.profile}")
        return 1
    try:
        profile = json.loads(args.profile.read_text())
    except json.JSONDecodeError as e:
        print(f"{RED}FAIL{RESET}  {args.profile} is not valid JSON: {e}")
        return 1

    corpus = load_corpus_quotes(args.chunks)
    rep, counts = validate(profile, corpus)

    if not args.quiet:
        print(f"{BOLD}profile QA{RESET}  {args.profile}")
        total = sum(counts.values())
        print(f"  {total} fact(s): " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
        if corpus is None:
            print(f"  {YELLOW}note{RESET}  {args.chunks} not found - skipped verbatim quote checking")
        else:
            print(f"  {DIM}quotes checked verbatim against {args.chunks.name}{RESET}")
        print()

        for label, items, color in (
            ("ERROR", rep.errors, RED),
            ("BLOCKER", rep.blockers, RED),
            ("WARNING", rep.warnings, YELLOW),
        ):
            for msg in items:
                print(f"  {color}{label:<8}{RESET}{msg}")
        if rep.errors or rep.blockers or rep.warnings:
            print()

    if rep.failed:
        print(
            f"{RED}{BOLD}FAIL{RESET}  {len(rep.errors)} error(s), {len(rep.blockers)} demo blocker(s), "
            f"{len(rep.warnings)} warning(s)"
        )
        return 1

    print(f"{GREEN}{BOLD}PASS{RESET}  schema clean, no unresolved conflicts, {len(rep.warnings)} warning(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
