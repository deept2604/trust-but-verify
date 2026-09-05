"""The on-stage walkthrough: pretty-print a handful of answered questions.

Reads state/profile.json and prints, for each question id given, the question,
the answer, its export status tag, and the evidence quote and source behind it -
or, for a conflict, both competing claims side by side.

Readability is the whole point. Nothing here computes anything; it is a display
layer over the profile the engine already wrote.

    python3 demo/run_demo.py                    # the rehearsed four
    python3 demo/run_demo.py 1 6 41 61          # any ids, in the order given
    python3 demo/run_demo.py --all              # every answered question
    python3 demo/run_demo.py --pause            # wait for Enter between each
    python3 demo/run_demo.py --no-color         # for piping or a projector

The four rehearsed moments, in order:
    1. verified from the docs, with a real citation
    2. the agent asks, because no document answers it
    3. two documents disagree - the agent refuses to guess
    4. a correction - the human overrides and the agent remembers
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILE = REPO_ROOT / "state" / "profile.json"

# The engine's rehearsed path (docs/track_b_notes.md), in its order. These are the
# ids actually present in state/profile.json after `main.py --reset --only 42 13 61`.
# NOTE: that rehearsal profile holds only these three, so moments 1 and 2 from
# docs/pitch.md - a clean verified-from-docs answer and a plain "no document says,
# so it asks" - need a full run to be demoable. Pass ids explicitly for those.
DEFAULT_IDS = ["42", "13", "61"]

EXPORT_TAG = {
    "verified_from_docs": "VERIFIED FROM COMPANY DOCS",
    "confirmed_by_user": "CONFIRMED BY USER",
    "unknown": "UNKNOWN - NEEDS CONFIRMATION",
    # `conflict` is internal-only; the exporter never writes it. Shown here so
    # the audience can see what the agent is holding back and why.
    "conflict": "CONFLICT - WITHHELD, AWAITING A HUMAN",
}

C = {
    "reset": "\033[0m", "bold": "\033[1m", "dim": "\033[2m",
    "green": "\033[32m", "amber": "\033[33m", "red": "\033[31m",
    "blue": "\033[36m", "grey": "\033[90m",
}
STATUS_COLOR = {
    "verified_from_docs": "green",
    "confirmed_by_user": "blue",
    "unknown": "grey",
    "conflict": "red",
}


def paint(text: str, *styles: str) -> str:
    if not C["reset"]:
        return text
    return "".join(C[s] for s in styles) + text + C["reset"]


def wrap(text: str, width: int, indent: str = "") -> str:
    out = []
    for para in str(text).split("\n"):
        para = para.strip()
        if not para:
            continue
        out += textwrap.wrap(
            para, width=width, initial_indent=indent, subsequent_indent=indent
        ) or [indent]
    return "\n".join(out)


def rule(width: int, char: str = "─") -> str:
    return paint(char * width, "grey")


def pretty_value(value) -> str:
    """Claim values arrive as dicts, or as JSON strings; render them for a projector.

    The engine currently writes them as JSON text ('{"geo_redundancy": "multi_region"}'),
    which reads badly on a screen, so unpack that back into "geo_redundancy: multi_region".
    """
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("{") or text.startswith("["):
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                return text
        else:
            return text
    if isinstance(value, dict):
        # Drop empty members - the engine emits things like "axes": {} that are
        # just noise on a projector.
        parts = [f"{k}: {pretty_value(v)}" for k, v in value.items() if v not in (None, "", {}, [])]
        return ", ".join(parts) or "—"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value)


def render_evidence(items: list, width: int) -> list[str]:
    lines = []
    for item in items:
        if not isinstance(item, dict):
            continue
        source = str(item.get("source") or "unknown source")
        section = str(item.get("section") or "").strip()
        quote = str(item.get("quote") or "").strip()

        cite = source if section in ("", "-") else f"{source}  ·  {section}"
        lines.append(paint(wrap(cite, width - 4, "  "), "bold"))
        if quote:
            lines.append(paint(wrap(f'"{quote}"', width - 6, "    "), "dim"))
    return lines


def render_conflict(conflict: dict, width: int) -> list[str]:
    lines = []
    claims = conflict.get("claims") or []
    if claims:
        lines.append("  " + paint("The documents disagree:", "red", "bold"))
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        source = str(claim.get("source") or "unknown source")
        value = claim.get("value")
        head = source + (f"  →  {pretty_value(value)}" if value not in (None, "", {}, []) else "")
        lines.append(paint(wrap(head, width - 6, "    "), "bold"))
        quote = str(claim.get("quote") or "").strip()
        if quote:
            lines.append(paint(wrap(f'"{quote}"', width - 8, "      "), "dim"))

    resolution = (conflict.get("resolution") or "").strip()
    if resolution:
        who = " (resolved by the user)" if conflict.get("resolved_by") == "user" else ""
        lines.append("")
        lines.append("  " + paint("Resolved:" + who, "blue", "bold"))
        lines.append(wrap(resolution, width - 4, "    "))
    else:
        lines.append("")
        lines.append("  " + paint("No answer exported. The agent will not pick a side.", "red"))
    return lines


def render_history(history: list, width: int) -> list[str]:
    lines = ["  " + paint(f"Corrected {len(history)} time(s) — earlier answers kept:", "amber", "bold")]
    for i, prior in enumerate(history, start=1):
        if not isinstance(prior, dict):
            continue
        status = str(prior.get("status") or "?")
        value = str(prior.get("value") or "(no value)")
        lines.append(paint(wrap(f"{i}. [{status}] {value}", width - 6, "    "), "dim"))
    return lines


def _badge_suffix(fact: dict, status: str) -> str:
    """Confidence for a doc-derived answer, attribution for a human one."""
    confidence = fact.get("confidence")
    if status == "verified_from_docs" and isinstance(confidence, (int, float)):
        return f"   confidence {float(confidence):.2f}"
    who = (fact.get("answered_by") or "").strip()
    if who:
        return f"   answered by {who}"
    return ""


def render_question(qid: str, fact: dict, width: int) -> str:
    status = str(fact.get("status") or "unknown")
    tag = EXPORT_TAG.get(status, status.upper())
    color = STATUS_COLOR.get(status, "grey")

    out = [
        "",
        rule(width),
        paint(f"Q{qid}", "bold") + paint(f"   {fact.get('topic') or ''}", "grey"),
        "",
        wrap(fact.get("question") or "(no question text)", width, "  "),
        "",
        "  " + paint(f" {tag} ", color, "bold")
        + paint(_badge_suffix(fact, status), "grey"),
        "",
    ]

    value = (fact.get("value") or "").strip()
    if value:
        out.append(wrap(value, width, "  "))
    elif status == "conflict":
        out.append(paint(wrap("Withheld — see below.", width, "  "), "dim"))
    else:
        out.append(paint(wrap("No answer yet. This goes to the vendor contact.", width, "  "), "dim"))

    evidence = fact.get("evidence") or []
    conflict = fact.get("conflict") or {}
    history = fact.get("history") or []

    # A conflict block already shows both sources' quotes, so it replaces the
    # plain evidence block rather than printing the same quotes twice.
    if conflict.get("claims"):
        out.append("")
        out += render_conflict(conflict, width)
    elif status == "conflict":
        out.append("")
        out += render_conflict({"claims": evidence}, width)
    elif evidence:
        out.append("")
        out.append("  " + paint("Evidence", "grey"))
        out += render_evidence(evidence, width)
    elif fact.get("asked_at"):
        out.append("")
        out.append("  " + paint(f"Asked the user at {fact['asked_at']} — no document answered it.", "grey"))

    if history:
        out.append("")
        out += render_history(history, width)

    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pretty-print demo questions from state/profile.json.")
    parser.add_argument("ids", nargs="*", help=f"question ids in display order (default: {' '.join(DEFAULT_IDS)})")
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--all", action="store_true", help="every answered question, in id order")
    parser.add_argument("--pause", action="store_true", help="wait for Enter between questions")
    parser.add_argument("--width", type=int, default=0, help="wrap width (default: terminal width, max 100)")
    parser.add_argument("--no-color", action="store_true")
    args = parser.parse_args(argv)

    if args.no_color or not sys.stdout.isatty():
        for k in C:
            C[k] = ""

    width = args.width or min(shutil.get_terminal_size((88, 24)).columns, 100)

    if not args.profile.exists():
        print(f"no profile at {args.profile}", file=sys.stderr)
        return 1
    try:
        facts = json.loads(args.profile.read_text()).get("facts") or {}
    except json.JSONDecodeError as e:
        print(f"{args.profile} is not valid JSON: {e}", file=sys.stderr)
        return 1

    if args.all:
        ids = sorted(facts, key=lambda k: int(k) if k.isdigit() else 1_000)
    else:
        ids = args.ids or DEFAULT_IDS

    print()
    print(paint("  TRUST BUT VERIFY", "bold") + paint("   ·   vendor security questionnaire, answered from the company's own documents", "grey"))

    missing = []
    shown = 0
    for qid in ids:
        fact = facts.get(str(qid))
        if not isinstance(fact, dict):
            missing.append(str(qid))
            continue
        print(render_question(str(qid), fact, width))
        shown += 1
        if args.pause and shown < len(ids):
            try:
                input(paint("\n    [Enter]", "grey"))
            except (EOFError, KeyboardInterrupt):
                print()
                break

    print()
    print(rule(width))
    counts: dict[str, int] = {}
    for fact in facts.values():
        if isinstance(fact, dict):
            counts[str(fact.get("status"))] = counts.get(str(fact.get("status")), 0) + 1
    summary = "   ".join(
        f"{EXPORT_TAG.get(k, k).split(' - ')[0].title()}: {paint(str(v), 'bold')}"
        for k, v in sorted(counts.items(), key=lambda kv: -kv[1])
    )
    print(f"  {len(facts)} questions   ·   {summary}")
    if missing:
        print(paint(f"  (no fact recorded for: {', '.join(missing)})", "grey"))
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
