"""Export state/profile.json into a filled copy of the vendor questionnaire.

Track C (Surface). Reads the frozen contract in docs/profile_schema.md and writes
`output/Regodit_Questionnaire_Filled.xlsx` — a full copy of the original workbook
with three columns populated on each of the 66 numbered question rows:

    C  Vendor Response                 the answer, or the Unknown placeholder
    D  Comments / Clarification        export status tag + conflict/audit notes
    E  Source of information/Evidence  "<file> - <section>: \"<quote>\""

Rules that come straight from the contract and are not negotiable here:
  * The original workbook is opened read-only and never written back to.
  * Only three *export* tags ever reach the sheet. `status: "conflict"` is an
    internal, transient state; if the exporter sees one it downgrades the row to
    Unknown and refuses to guess a value.
  * A missing question_id is "not yet answered", not an error.

Any PRISM tracing failure is swallowed — a tracing problem must never be the
reason the deliverable fails to build.
"""
from __future__ import annotations

import argparse
import json
import sys
from contextlib import contextmanager
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment

REPO_ROOT = Path(__file__).resolve().parent.parent

# The repo's tracing package is named `trace`, which collides with the stdlib
# module of the same name. Putting the repo root first makes `trace.tracer`
# resolve to ours whether this file is run as a script or as `-m agent.export...`.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_SOURCE = (
    REPO_ROOT
    / "Files By Regodit"
    / "1. Sample_Vendor questionnaire"
    / "Regodit_Comprehensive_Vendor_Security_Questionnaire_Clean.xlsx"
)
DEFAULT_PROFILE = REPO_ROOT / "state" / "profile.json"
DEFAULT_OUT = REPO_ROOT / "output" / "Regodit_Questionnaire_Filled.xlsx"

SHEET_NAME = "Vendor Security Responses"
COL_ID, COL_QUESTION, COL_RESPONSE, COL_COMMENTS, COL_EVIDENCE = 1, 2, 3, 4, 5

TAG_VERIFIED = "Verified from company docs"
TAG_CONFIRMED = "Confirmed by user"
TAG_UNKNOWN = "Unknown - needs confirmation"

# Internal fact status -> export tag. Anything not listed (including the
# transient "conflict") falls through to TAG_UNKNOWN.
STATUS_TO_TAG = {
    "verified_from_docs": TAG_VERIFIED,
    "confirmed_by_user": TAG_CONFIRMED,
    "unknown": TAG_UNKNOWN,
}


# --------------------------------------------------------------------------
# tracing: best-effort, never fatal
# --------------------------------------------------------------------------
class _SafeTracer:
    """Wraps RegoditTracer so no tracing failure can break the export.

    RegoditTracer.step() deliberately re-raises the wrapped exception; that is
    correct for the interview loop but wrong here, so every call path is guarded
    and degrades to a no-op.
    """

    def __init__(self, enabled: bool = True):
        self._inner = None
        if not enabled:
            return
        try:
            from trace.tracer import RegoditTracer

            self._inner = RegoditTracer(agent_name="regodit-questionnaire-export")
        except Exception as e:  # noqa: BLE001 - tracing is never fatal
            print(f"[export] tracing unavailable, continuing without it: {e}", file=sys.stderr)

    @contextmanager
    def step(self, step_type: str, label: str, **kwargs):
        if self._inner is None:
            yield {}
            return
        try:
            cm = self._inner.step(step_type, label, **kwargs)
            record = cm.__enter__()
        except Exception as e:  # noqa: BLE001
            print(f"[export] tracing step failed to start: {e}", file=sys.stderr)
            yield {}
            return
        try:
            yield record
        finally:
            try:
                cm.__exit__(None, None, None)
            except Exception as e:  # noqa: BLE001
                print(f"[export] tracing step failed to close: {e}", file=sys.stderr)

    def submit(self, final_status: str = "success") -> None:
        if self._inner is None:
            return
        try:
            self._inner.submit(final_status=final_status)
        except Exception as e:  # noqa: BLE001
            print(f"[export] PRISM submission failed, export is unaffected: {e}", file=sys.stderr)


# --------------------------------------------------------------------------
# rendering one fact into the three cells
# --------------------------------------------------------------------------
def _clean(text) -> str:
    return " ".join(str(text).split()) if text not in (None, "") else ""


def render_evidence(fact: dict) -> str:
    """Column E: one line per evidence item, verbatim quotes kept."""
    lines = []
    for item in fact.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        source, section, quote = (_clean(item.get(k)) for k in ("source", "section", "quote"))
        head = " - ".join(p for p in (source, section) if p)
        if quote:
            lines.append(f'{head}: "{quote}"' if head else f'"{quote}"')
        elif head:
            lines.append(head)
    return "\n".join(lines)


def render_comments(fact: dict, tag: str, downgrade: str | None) -> str:
    """Column D: the export status tag, then any audit notes worth carrying over.

    `downgrade` is None for a normally-answered row, "conflict" for an unresolved
    conflict, or "unrecognised" for a status this exporter does not know about.
    """
    notes = [tag]

    conflict = fact.get("conflict") or {}
    claims = conflict.get("claims") or []
    resolution = _clean(conflict.get("resolution"))

    if downgrade == "conflict":
        # Unresolved conflict. Flag that sources disagree; never pick a side.
        sources = sorted({_clean(c.get("source")) for c in claims if isinstance(c, dict) and c.get("source")})
        detail = f" ({', '.join(sources)})" if sources else ""
        notes.append(
            "Sources in our documentation disagree on this answer"
            f"{detail}; withheld pending confirmation by the vendor contact."
        )
    elif downgrade == "unrecognised":
        # Shouldn't happen against a conforming profile.json, but if the engine
        # adds a status the exporter doesn't know, fail closed rather than guess.
        notes.append("This answer is still being reviewed internally and has not been released.")
    elif resolution:
        who = conflict.get("resolved_by")
        notes.append(
            f"Conflicting source statements were reconciled"
            f"{' by the vendor contact' if who == 'user' else ''}: {resolution}"
        )

    confidence = fact.get("confidence")
    if tag is TAG_VERIFIED and isinstance(confidence, (int, float)):
        notes.append(f"Grounding confidence: {float(confidence):.2f} (how strongly the quoted text supports this answer).")

    answered_by = _clean(fact.get("answered_by"))
    if tag is TAG_CONFIRMED and answered_by:
        notes.append(f"Answered by: {answered_by}.")

    history = fact.get("history") or []
    if history:
        notes.append(f"Answer revised {len(history)} time(s) during the interview; prior versions retained in the audit log.")

    return "\n".join(notes)


def render_fact(fact: dict | None) -> tuple[str, str, str]:
    """Return (response, comments, evidence) cell values for one question row."""
    if not fact:
        # Missing key = not yet answered. Contract says that is not an error.
        return TAG_UNKNOWN, TAG_UNKNOWN, ""

    status = fact.get("status")
    tag = STATUS_TO_TAG.get(status, TAG_UNKNOWN)
    value = _clean(fact.get("value"))

    # A row only carries a real answer if it has both an answered tag and a value.
    # `conflict` (or any unrecognised status) lands here as TAG_UNKNOWN and is
    # downgraded without guessing.
    downgrade = None
    if status == "conflict" or (tag is TAG_UNKNOWN and (fact.get("conflict") or {}).get("claims")):
        downgrade = "conflict"
    elif tag is TAG_UNKNOWN and status not in ("unknown", None):
        downgrade = "unrecognised"

    if tag is TAG_UNKNOWN or not value:
        return TAG_UNKNOWN, render_comments(fact, TAG_UNKNOWN, downgrade), ""

    return value, render_comments(fact, tag, None), render_evidence(fact)


# --------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------
def load_profile(path: Path) -> dict:
    if not path.exists():
        print(f"[export] no profile at {path}; exporting an all-unknown questionnaire.", file=sys.stderr)
        return {"facts": {}}
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise SystemExit(f"[export] {path} is not valid JSON: {e}")
    facts = data.get("facts")
    if not isinstance(facts, dict):
        raise SystemExit(f"[export] {path} has no 'facts' object - check docs/profile_schema.md")
    return data


def export(source: Path, profile_path: Path, out_path: Path, trace: bool = True) -> dict:
    tracer = _SafeTracer(enabled=trace)

    with tracer.step("tool", "load profile", tool_name="profile_store", input_summary=str(profile_path)) as rec:
        profile = load_profile(profile_path)
        facts = profile.get("facts") or {}
        rec["output_summary"] = f"{len(facts)} fact(s) loaded"

    with tracer.step("tool", "open questionnaire", tool_name="openpyxl", input_summary=source.name) as rec:
        if not source.exists():
            raise SystemExit(f"[export] source questionnaire not found: {source}")
        workbook = openpyxl.load_workbook(source)  # read only; never saved back
        if SHEET_NAME not in workbook.sheetnames:
            raise SystemExit(f"[export] sheet '{SHEET_NAME}' missing from {source.name}")
        sheet = workbook[SHEET_NAME]
        rec["output_summary"] = f"{len(workbook.sheetnames)} sheets"

    counts = {TAG_VERIFIED: 0, TAG_CONFIRMED: 0, TAG_UNKNOWN: 0}
    seen_ids: list[str] = []
    drift: list[str] = []

    with tracer.step("tool", "fill responses", tool_name="openpyxl") as rec:
        for row in range(1, sheet.max_row + 1):
            raw_id = sheet.cell(row, COL_ID).value
            if not isinstance(raw_id, (int, float)) or isinstance(raw_id, bool):
                continue  # "Topic" separator rows and the header block
            qid = str(int(raw_id))
            seen_ids.append(qid)

            fact = facts.get(qid)
            if isinstance(fact, dict):
                sheet_q = _clean(sheet.cell(row, COL_QUESTION).value)
                fact_q = _clean(fact.get("question"))
                if fact_q and sheet_q and fact_q != sheet_q:
                    drift.append(qid)
            else:
                fact = None

            response, comments, evidence = render_fact(fact)
            for col, text in (
                (COL_RESPONSE, response),
                (COL_COMMENTS, comments or None),
                (COL_EVIDENCE, evidence or None),
            ):
                cell = sheet.cell(row, col)
                cell.value = text
                # Answers, notes and quotes are long and multi-line; without wrap
                # Excel collapses them to an unreadable single line. Keep every
                # other alignment attribute the workbook already set.
                cell.alignment = Alignment(
                    horizontal=cell.alignment.horizontal,
                    vertical="top",
                    wrap_text=True,
                )

            tag = comments.split("\n", 1)[0] if comments else TAG_UNKNOWN
            counts[tag] = counts.get(tag, 0) + 1

        rec["output_summary"] = f"{len(seen_ids)} rows filled"

    unmatched = sorted(set(facts) - set(seen_ids), key=lambda k: (len(k), k))
    if unmatched:
        print(f"[export] warning: profile has question_id(s) not in the sheet: {', '.join(unmatched)}", file=sys.stderr)
    if drift:
        print(
            f"[export] warning: question text differs between profile.json and the sheet for id(s): "
            f"{', '.join(drift)} - the questionnaire wording wins in the export.",
            file=sys.stderr,
        )

    with tracer.step("tool", "save workbook", tool_name="openpyxl", input_summary=str(out_path)) as rec:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(out_path)
        rec["output_summary"] = f"wrote {out_path.name}"

    tracer.submit("success")

    return {
        "rows": len(seen_ids),
        "counts": counts,
        "unmatched": unmatched,
        "drift": drift,
        "out": out_path,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="original questionnaire (read-only)")
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE, help="state/profile.json")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="filled workbook to write")
    parser.add_argument("--expect", type=int, default=66, help="expected number of question rows (0 to skip the check)")
    parser.add_argument("--no-trace", action="store_true", help="skip PRISM tracing entirely")
    args = parser.parse_args(argv)

    result = export(args.source, args.profile, args.out, trace=not args.no_trace)

    print(f"Wrote {result['out']}")
    print(f"  rows filled              {result['rows']}")
    for tag in (TAG_VERIFIED, TAG_CONFIRMED, TAG_UNKNOWN):
        print(f"  {tag:<24} {result['counts'].get(tag, 0)}")

    if args.expect and result["rows"] != args.expect:
        print(f"[export] ERROR: expected {args.expect} question rows, filled {result['rows']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
