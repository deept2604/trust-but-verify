"""Structured extraction of assessment findings and remediation SLAs.

This exists because regex-over-prose could not tell a policy describing a
remediation *process* ("weaknesses are remediated under the Vulnerability and
Patch Management Policy") from a *status claim* about actual findings. That
ambiguity is why the earlier `finding_status` antonym axis produced only false
positives and was removed.

A findings table is not prose — it is a table with a status column. Parsing it
as rows gives an unambiguous, countable claim ("20 of 20 findings are Open, the
worst is CVSS 8.1 High") that can be compared against a dated policy SLA and
against an assurance report's clean opinion.

Everything here is derived from the corpus. No severity, timeline or date is
hardcoded — if Regodit changes the policy, the numbers change with it.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

# "1 | Missing Authentication ... | ...desc... | 8.1 | 🟠 High | Open"
# The criticality cell carries a colour emoji, so match loosely up to the word.
FINDING_ROW = re.compile(
    r"^\s*(?P<num>\d{1,3})\s*\|\s*"
    r"(?P<name>[^|]{6,160}?)\s*\|\s*"
    r"(?P<desc>[^|]{0,300}?)\s*\|\s*"
    r"(?P<cvss>\d{1,2}(?:\.\d)?)\s*\|\s*"
    r"[^|]*?(?P<severity>Critical|High|Medium|Moderate|Low|Informational)\s*\|\s*"
    r"(?P<status>Open|Closed|Remediated|Resolved|Fixed|In[ -]Progress|Accepted|Risk[ -]Accepted)"
    r"\s*$",
    re.I,
)

OPEN_STATUSES = {"open", "in progress", "in-progress"}

# Both shapes Track A's chunker emits for the policy's SLA table:
#   "Severity: High; Remediation Timeline: Within 30 days; Notes: ..."
#   "High | Within 30 days | Scheduled into the current work cycle."
SLA_ROW = re.compile(
    r"(?:Severity:\s*)?(?P<severity>Critical|High|Medium|Moderate|Low)\s*"
    r"(?:;\s*Remediation Timeline:\s*|\|\s*)"
    r"(?P<timeline>Within\s*\d{1,4}\s*(?:calendar\s*)?days?|Best[ -]effort)",
    re.I,
)

REPORT_DATE = re.compile(
    r"(?:Final Report Delivered|Report Date|Date of Report|Report Issued)\s*[|:]\s*"
    r"(?P<date>\d{4}-\d{2}-\d{2}|\d{2}-\d{2}-\d{2})",
    re.I,
)

# A clean assurance opinion, but only where the surrounding text is actually
# about vulnerability/penetration testing — a clean opinion on, say, HR controls
# says nothing about whether pentest findings were fixed.
CLEAN_OPINION = re.compile(r"no exceptions noted|operated effectively|suitably designed", re.I)
VULN_CONTEXT = re.compile(
    r"vulnerabilit|penetration|pen test|remediat|patch|scan|security testing", re.I
)

SEVERITY_ORDER = {"critical": 5, "high": 4, "medium": 3, "moderate": 3, "low": 2,
                  "informational": 1}


@dataclass
class Finding:
    number: int
    name: str
    cvss: float
    severity: str
    status: str
    source: str
    section: str
    row: str

    @property
    def is_open(self) -> bool:
        return self.status.lower().replace("-", " ") in OPEN_STATUSES


@dataclass
class SLA:
    """A remediation timeline, kept with the verbatim line it was read from.

    Evidence quotes must be verbatim from the corpus — a summary like
    "High: remediated within 30 days" reads fine but is not a citation, and the
    profile validator rejects it. Keep the source line so the claim can quote it.
    """
    severity: str
    days: Optional[int]  # None = "best effort"
    source: str
    section: str
    row: str


@dataclass
class Assessment:
    findings: list = field(default_factory=list)
    slas: dict = field(default_factory=dict)          # severity -> days (None = best effort)
    sla_rows: dict = field(default_factory=dict)      # severity -> SLA (with verbatim row)
    report_dates: dict = field(default_factory=dict)  # source -> date
    clean_opinions: list = field(default_factory=list)  # (source, section, sentence)

    @property
    def sources(self) -> list:
        return list(dict.fromkeys(f.source for f in self.findings))

    @property
    def open_findings(self) -> list:
        return [f for f in self.findings if f.is_open]

    def worst_open(self) -> Optional[Finding]:
        if not self.open_findings:
            return None
        return max(self.open_findings,
                   key=lambda f: (SEVERITY_ORDER.get(f.severity.lower(), 0), f.cvss))

    def report_date_for(self, source: str) -> Optional[date]:
        return self.report_dates.get(source)


def _parse_date(raw: str) -> Optional[date]:
    for fmt in ("%Y-%m-%d", "%m-%d-%y", "%d-%m-%y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _parse_timeline(raw: str) -> Optional[int]:
    match = re.search(r"(\d{1,4})", raw)
    return int(match.group(1)) if match else None  # "Best effort" -> None


def extract(chunks: list) -> Assessment:
    """Scan the WHOLE corpus, not retrieved hits.

    Retrieval is question-driven and the findings table's own words ("Clickjacking",
    "HSTS") look nothing like the question that needs it. The table is small and the
    corpus is a few hundred chunks, so scanning all of it once is both cheaper and
    more reliable than hoping BM25 surfaces it.
    """
    assessment = Assessment()
    seen_rows = set()
    for chunk in chunks:
        source, section = chunk["source"], str(chunk.get("section", ""))
        for line in chunk["text"].split("\n"):
            match = FINDING_ROW.match(line)
            if match:
                key = (source, match.group("num"), match.group("name")[:40])
                if key in seen_rows:
                    continue
                seen_rows.add(key)
                assessment.findings.append(Finding(
                    number=int(match.group("num")),
                    name=match.group("name").strip(),
                    cvss=float(match.group("cvss")),
                    severity=match.group("severity").strip(),
                    status=match.group("status").strip(),
                    source=source, section=section, row=line.strip(),
                ))
                continue
            sla = SLA_ROW.search(line)
            if sla and "remediation timeline" in line.lower():
                severity = sla.group("severity").lower()
                if severity not in assessment.slas:
                    days = _parse_timeline(sla.group("timeline"))
                    assessment.slas[severity] = days
                    assessment.sla_rows[severity] = SLA(
                        severity=sla.group("severity"), days=days,
                        source=source, section=section, row=line.strip())

        for match in REPORT_DATE.finditer(chunk["text"]):
            parsed = _parse_date(match.group("date"))
            if parsed and (source not in assessment.report_dates
                           or parsed > assessment.report_dates[source]):
                assessment.report_dates[source] = parsed

        for sentence in re.split(r"(?<=[.!?])\s+|\n", chunk["text"]):
            if CLEAN_OPINION.search(sentence) and VULN_CONTEXT.search(sentence):
                assessment.clean_opinions.append((source, section, sentence.strip()))

    return assessment
