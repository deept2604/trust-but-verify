"""Claims that come from tables and dates, not prose.

A findings table is not a paragraph. Running it through a sentence splitter
shreds the rows, and the citation for "have the findings been remediated?"
becomes whichever Informational row happened to survive - instead of the CVSS
8.1 High that is the actual answer.

This reuses agent/findings.py, which already parses that table properly and is
covered by the v1 test suite. Reusing it beats reimplementing it badly.

It also derives the claim that no single sentence in the corpus states: how far
past its own remediation SLA an open finding is. That number - 304 days for a
High that the company's policy says to fix in 30 - is computed from the findings
table, the policy's SLA table, and the report date, so it stays true if any of
those change.
"""
from __future__ import annotations

from datetime import date

from v2.store import Claim


def extract(chunks: list[dict]) -> list[Claim]:
    from agent import findings as v1findings

    assessment = v1findings.extract(chunks)
    claims: list[Claim] = []

    worst = assessment.worst_open()
    if worst:
        claims.append(Claim(
            subject="assessment findings", predicate="findings_status", value="open",
            quote=worst.row.strip(), source=worst.source, section=worst.section,
            doc_type="vapt", confidence=0.99,
            asserted_on=str(assessment.report_date_for(worst.source) or ""),
            extractor="structured"))

        n_open, n_total = len(assessment.open_findings), len(assessment.findings)
        claims.append(Claim(
            subject="assessment findings", predicate="open_finding_count",
            value=f"{n_open}_of_{n_total}", quote=worst.row.strip(),
            source=worst.source, section=worst.section, doc_type="vapt",
            confidence=0.99, extractor="structured"))

        # Overdue against the company's own policy, not an invented benchmark.
        report_date = assessment.report_date_for(worst.source)
        sla = assessment.sla_rows.get(worst.severity.lower())
        if report_date and sla and sla.days is not None:
            elapsed = (date.today() - report_date).days
            if elapsed > sla.days:
                claims.append(Claim(
                    subject="assessment findings", predicate="sla_status",
                    value=f"breached_by_{elapsed - sla.days}_days",
                    quote=sla.row.strip(), source=sla.source, section=sla.section,
                    doc_type="policy", confidence=0.99, asserted_on=str(report_date),
                    extractor="structured"))

    for source, section, sentence in assessment.clean_opinions:
        claims.append(Claim(
            subject="assessment findings", predicate="findings_status", value="remediated",
            quote=sentence.strip(), source=source, section=section, doc_type="soc2",
            confidence=0.9, extractor="structured"))

    return claims
