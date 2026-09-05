"""Conflict detection, cheapest-first.

Three detectors, all scoped to ONE question at a time — no corpus-wide diffing:

  1. doc_vs_user     — the user's answer contradicts a retrieved document fact.
                       Built first: it is the one that fires on demand in a demo.
  2. cross_source    — >=2 DIFFERENT documents bear on the question and their
                       claims are incompatible.
  3. findings_status — a parsed findings TABLE contradicts a dated policy SLA or
                       an assurance report's clean opinion. Structured, not
                       regex-over-prose: see agent/findings.py for why.

`conflict` is an internal, transient status (docs/profile_schema.md). It must
resolve to confirmed_by_user before export; resolve() is the only way out.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from agent import findings as findings_mod

# Only questions that ask about the STATUS of findings. Deliberately narrow:
# "What are the documented remediation timelines?" (Q40) asks about the policy,
# not about whether anything was actually fixed, and must not fire.
FINDINGS_STATUS_QUESTION = re.compile(
    r"(finding|vulnerabilit)[^.?]{0,60}(remediat|resolv|closed|fixed|addressed)"
    r"|remediat[^.?]{0,60}(finding|vulnerabilit|penetration|pen test)",
    re.I,
)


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


def findings_status(card: dict, assessment, today: Optional[date] = None) -> Optional[Conflict]:
    """Open findings in a parsed table vs. what the paperwork claims.

    Two independent contradictions, both reported together when both hold:

      * vs SLA       — findings are still Open past the remediation window the
                       company's own policy commits to, measured from the
                       report's own delivery date.
      * vs assurance — a different document asserts findings were remediated
                       (or records no exceptions) while the table says otherwise.

    No LLM call and no fuzzy matching: these are counted rows and dated
    arithmetic, so it is safe to show a judge.
    """
    if not FINDINGS_STATUS_QUESTION.search(card["question"]):
        return None
    open_findings = assessment.open_findings
    if not open_findings:
        return None

    today = today or date.today()
    worst = assessment.worst_open()
    source = worst.source
    reasons, claims = [], []

    claims.append({
        "source": source,
        "section": worst.section or "Findings summary table",
        "quote": worst.row,
        "value": (f"{len(open_findings)} of {len(assessment.findings)} findings still Open; "
                  f"worst CVSS {worst.cvss} ({worst.severity})"),
    })

    # --- vs the company's own remediation SLA -------------------------------
    report_date = assessment.report_date_for(source)
    if report_date:
        elapsed = (today - report_date).days
        breaches = []
        for finding in open_findings:
            days = assessment.slas.get(finding.severity.lower())
            if days is not None and elapsed > days:
                breaches.append((finding, days))
        if breaches:
            finding, days = max(
                breaches,
                key=lambda b: findings_mod.SEVERITY_ORDER.get(b[0].severity.lower(), 0))
            reasons.append(
                f"{len(breaches)} of them are past the remediation window the company's own "
                f"policy commits to — {finding.severity} findings within {days} days, and "
                f"{elapsed} days have passed since the report was delivered on {report_date}")
            # Quote the policy's own line verbatim — a paraphrase is not a
            # citation, and the profile validator rejects one that cannot be
            # found in chunks.jsonl.
            sla_row = assessment.sla_rows.get(finding.severity.lower())
            if sla_row:
                claims.append({
                    "source": sla_row.source,
                    "section": sla_row.section,
                    "quote": sla_row.row,
                    "value": f"SLA {days} days, elapsed {elapsed} days",
                })

    # --- vs an assurance report's clean opinion -----------------------------
    # Pick the SHARPEST opinion, not the first one scanned: prefer a clause that
    # names remediation of findings outright, and prefer the shortest such clause
    # so the quote shown to a human is the claim itself, not a run-on paragraph
    # that happens to contain it.
    candidates = []
    for op_source, op_section, sentence in assessment.clean_opinions:
        if op_source == source:
            continue
        for clause in re.split(r";\s+", sentence):
            clause = clause.strip()
            if not re.search(r"remediat|no exceptions noted", clause, re.I):
                continue
            specificity = bool(re.search(r"finding|vulnerabilit|penetration", clause, re.I))
            candidates.append((specificity, -len(clause), op_source, op_section, clause))
    if candidates:
        _, _, op_source, op_section, clause = max(candidates)
        reasons.append(f"{op_source} nonetheless reports findings as remediated / "
                       f"no exceptions noted")
        claims.append({"source": op_source, "section": op_section, "quote": clause,
                       "value": "asserts findings remediated / no exceptions"})

    if not reasons:
        return None

    description = (
        f"{source} lists {len(open_findings)} of {len(assessment.findings)} findings still "
        f"Open (worst: #{worst.number} {worst.name}, CVSS {worst.cvss}, {worst.severity}); "
        + "; ".join(reasons) + "."
    )
    return Conflict(card["question_id"], "findings_status", description, claims,
                    "structured-findings-table")


def doc_vs_user(backend, card: dict, user_answer: str, hits) -> Optional[Conflict]:
    if not hits or not user_answer:
        return None
    result = backend.compare_user(card, user_answer, hits)
    if result.compatible:
        return None
    return Conflict(card["question_id"], "doc_vs_user", result.description,
                    result.claims, result.backend)
