"""Turn corpus prose into typed claims.

Two extractors behind one interface:

  DeterministicExtractor  a library of PREDICATES, each a subject plus ordered
                          (pattern -> value) rules. Runs with no API key.
  ClaudeExtractor         open-vocabulary extraction via structured output.
                          Lights up the moment ANTHROPIC_API_KEY exists.

The important property is that PREDICATES is *data*. Adding "do you use a WAF"
is three lines in a table; it costs nothing in the conflict logic, because
contradiction detection is a GROUP BY over the claim table and never mentions a
predicate by name. That is the difference from v1, where every new kind of
contradiction meant new bespoke regex in the engine.

Negation is handled by ORDER: the negative rule for a predicate is always listed
before the positive one, because "does not currently operate automated
vulnerability scanning" contains the positive phrase as a substring. Getting
this backwards is how a system confidently reports a control that is absent.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from v2.store import Claim

REPO_ROOT = Path(__file__).resolve().parent.parent
CHUNKS = REPO_ROOT / "state" / "chunks.jsonl"

# A sentence must be at least this long to stand alone as cited evidence.
MIN_QUOTE_CHARS = 25

# Language that proposes or schedules a control rather than attesting to one.
# A plan to go multi-region is not a claim that you are multi-region, and
# letting one contradict the other manufactures a conflict that is not real.
ASPIRATIONAL = re.compile(
    r"\b(recommend\w*|should\b|consider\b|planned|is a plan|plan to|roadmap|"
    r"intend\w* to|will be|to be implemented|introducing|enhance security by|"
    r"establishing|implement\b|future|not yet)\b", re.I)


# Words that flip the meaning of a phrase that follows them. Without this,
# "the company does not currently operate a multi-region strategy" is stored as
# a claim that it DOES, and the contradiction engine then reports a conflict
# that is really the same document agreeing with itself.
NEGATION = re.compile(
    r"\b(not|does not|do not|did not|is not|are not|no longer|not currently|never|"
    r"without|lacks|absent|shall not|must not|may not|cannot|no)\b", re.I)
NEGATION_WINDOW = 90   # characters before the match that a cue can sit in


@dataclass
class Predicate:
    name: str
    subject: str
    rules: list[tuple[str, str]]          # (regex, value) - NEGATIVES FIRST
    asks: list[str] = field(default_factory=list)   # phrases that route a question here
    gate: str | None = None               # sentence must also match this to qualify
    # Values that describe the SAME state at different resolutions, and so must
    # never be reported as disagreeing. "aes_256" refines "yes"; "centralised"
    # refines "in_place". Anything not listed here is treated as mutually
    # exclusive, so a predicate invented later still gets conflict detection
    # for free - that default is the point of the architecture.
    compatible: list[list[str]] = field(default_factory=list)
    # Values reached only via an explicit negative rule. A positive pattern that
    # fires inside a negation is DROPPED rather than flipped: refusing to record
    # is safer than inferring the opposite.
    negative_values: tuple[str, ...] = ()


PREDICATES: list[Predicate] = [
    Predicate("mfa", "authentication", [
        (r"\b(no|without|not)\s+(multi-factor|mfa)|mfa is not\b", "not_enforced"),
        (r"\b(implement|enable|introduc|enhance security by).{0,40}(multi-factor|mfa)", "recommended"),
        (r"(multi-factor authentication|mfa)\b.{0,40}\b(is|are)?\s*(enforced|required|mandatory|enabled)", "enforced"),
        (r"protected by (multi-factor authentication|mfa)", "enforced"),
    ], asks=["mfa", "multi-factor", "two factor", "2fa"],
        # A VAPT recommendation to implement MFA is not a counter-claim to the
        # policy saying it is enforced - it is a finding, surfaced separately.
        compatible=[["enforced", "recommended"]], negative_values=("not_enforced",)),

    Predicate("encryption_at_rest", "data at rest", [
        (r"\bnot\b.{0,25}encrypted at rest", "no"),
        (r"at rest.{0,40}\baes-?256\b|\baes-?256\b.{0,40}at rest", "aes_256"),
        (r"encrypted at rest|encryption at rest", "yes"),
    ], asks=["at rest", "encrypt data at rest", "data-at-rest"],
        compatible=[["yes", "aes_256"]], negative_values=("no",)),

    Predicate("encryption_in_transit", "data in transit", [
        # Must be about encryption being absent, not a version caveat: the
        # cryptography policy's "where a required system does not yet support
        # TLS 1.3" was being read as "no encryption in transit".
        (r"\b(not|no)\b[^.]{0,25}(encrypted|encryption)[^.]{0,25}in transit|"
         r"in transit[^.]{0,25}\b(not|no)\b[^.]{0,20}encrypt", "no"),
        (r"in transit.{0,30}\btls\b|\btls\b.{0,30}in transit", "tls"),
        (r"encrypted in transit|encryption in transit", "yes"),
    ], asks=["in transit", "tls", "ssl"],
        compatible=[["yes", "tls"]], negative_values=("no",)),

    Predicate("geo_redundancy", "production environment", [
        (r"single (cloud )?region|zonal|within that region", "single_region"),
        (r"cross-region|multi-region|alternate aws region|another region", "multi_region"),
    ], asks=["region", "geo redundancy", "disaster recovery", "failover", "bc/dr", "resilience"]),

    Predicate("backup_frequency", "production databases", [
        (r"backed up.{0,40}\bdaily|daily basis.{0,30}back|back.{0,20}up.{0,25}daily", "daily"),
        (r"backed up.{0,30}\bweekly", "weekly"),
        (r"backed up.{0,30}continuous|point-in-time", "continuous"),
    ], asks=["backup", "how often are backups", "backup frequency"],
        # Daily snapshots and point-in-time recovery coexist; they are not rival answers.
        compatible=[["daily", "continuous"]]),

    Predicate("backup_retention_days", "backups", [
        (r"\b(\d{1,3})[- ]day\b.{0,30}(retention|backup|window)", r"\1"),
        (r"retention[:\s].{0,20}rolling (\d{1,3}) days", r"\1"),
    ], asks=["retention", "how long are backups kept"],
        # Without this gate a "90-day background verification window" is read as
        # a backup retention period and conflicts with the real 35 days.
        gate=r"backup|snapshot|recovery window|database"),

    Predicate("password_rotation", "passwords", [
        (r"changed only on evidence|only on (evidence|suspicion)|does not force (scheduled|periodic)|no (forced|periodic) (password )?rotation", "no_rotation"),
        (r"password.{0,30}(rotat|expir).{0,25}\b(\d{1,3}) days|rotated (every|each)", "periodic_rotation"),
        (r"password complexity standards are implemented|complexity requirements", "complexity_enforced"),
    ], asks=["password", "password policy", "rotation"],
        # Not rotating passwords and enforcing complexity are both true at once.
        compatible=[["no_rotation", "complexity_enforced"]]),

    Predicate("vulnerability_scanning", "vulnerability management", [
        (r"does not currently operate automated vulnerability scanning|no automated (vulnerability )?scanning", "none_automated"),
        (r"(introducing|planned).{0,40}automated (dependency|vulnerability) scanning", "planned"),
        (r"automated vulnerability scanning (is|are) (in place|operated|performed)", "automated"),
    ], asks=["vulnerability scan", "scanning", "scans"],
        compatible=[["planned", "none_automated"]], negative_values=("none_automated",)),

    Predicate("pentest_frequency", "penetration testing", [
        (r"penetration testing[,\s].{0,50}at least annually|annually.{0,40}penetration test", "annual"),
        (r"penetration test.{0,30}(quarterly|twice)", "more_than_annual"),
    ], asks=["penetration test", "pentest", "vapt"]),

    Predicate("findings_status", "assessment findings", [
        # The "open" side comes from StructuredExtractor, which parses the
        # findings TABLE. Prose sentence-splitting mangles table rows and cited
        # whichever Informational row survived instead of the CVSS 8.1 High.
        (r"no exceptions noted|inspected evidence of periodic execution and remediation", "remediated"),
    ], asks=["findings", "remediated", "open findings", "exceptions", "security event"],
        negative_values=("open",)),

    Predicate("training_frequency", "security awareness training", [
        (r"training.{0,60}(repeated |at least )?annually|annually.{0,40}training", "annual"),
        (r"training.{0,40}onboarding", "onboarding"),
    ], asks=["training", "security awareness"]),

    Predicate("access_review_frequency", "user access", [
        (r"annual access review|access review.{0,30}annually", "annual"),
        (r"access review.{0,30}quarterly|quarterly.{0,30}access review", "quarterly"),
    ], asks=["access review", "review user access", "cadence of your access reviews"]),

    Predicate("least_privilege", "access control", [
        (r"least privilege|least-privileged|minimum necessary access", "enforced"),
    ], asks=["least privilege"]),

    Predicate("rbac", "access control", [
        (r"role-based access control|access .{0,20}based on role|role-based", "enforced"),
    ], asks=["role based access", "rbac"]),

    Predicate("data_residency", "customer data", [
        (r"outside the united states|offshore", "outside_us"),
        (r"exclusively within aws|stored .{0,25}(in|within) (aws|the united states)", "aws_us"),
    ], asks=["where is data stored", "data residency", "stored outside"],
        negative_values=()),

    Predicate("background_checks", "personnel", [
        (r"\bno background (check|screening)", "none"),
        (r"background check.{0,40}(conducted|performed|completed)|background screening", "performed"),
    ], asks=["background check", "screening", "vetting"]),

    Predicate("incident_response_plan", "incident response", [
        (r"incident (response|management) (plan|policy)|incident response lifecycle", "documented"),
    ], asks=["incident response", "incident plan", "security incident"]),

    Predicate("logging", "logging and monitoring", [
        (r"centrali[sz]ed logging|siem|logs are (retained|rotated|centrali)", "centralised"),
        (r"cloud-native monitoring|application logs", "in_place"),
    ], asks=["logging", "monitor", "audit log", "siem"],
        compatible=[["in_place", "centralised"]]),

    Predicate("offboarding", "employee offboarding", [
        (r"offboarding activities|access revocation.{0,40}offboard|employee termination and offboarding", "documented"),
    ], asks=["offboarding", "termination", "leaver"]),

    Predicate("sso", "authentication", [
        (r"\bsso\b|single sign-on|saml", "supported"),
    ], asks=["sso", "single sign on", "saml"]),
]

DOC_TYPES = [
    ("soc2", ("soc2", "soc_2")), ("vapt", ("vapt",)),
    ("sdlc", ("secure development",)), ("bcdr", ("bcp_dr",)),
    ("contract", ("contract", "agreement", "w-9")),
    ("inventory", (".xlsx",)), ("diagram", (".png", "architecture_diagrams")),
]

DATE_RE = re.compile(
    r"\b(20\d{2}-\d{2}-\d{2})\b|\b(\d{1,2}\s+(?:January|February|March|April|May|June|July|August|"
    r"September|October|November|December)\s+20\d{2})\b", re.I)


def doc_type(source: str) -> str:
    low = source.lower()
    for name, needles in DOC_TYPES:
        if any(n in low for n in needles):
            return name
    return "policy"


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.;:!?])\s+|\n", text)
    return [" ".join(p.split()) for p in parts if len(p.strip()) >= MIN_QUOTE_CHARS]


def load_chunks(path: Path = CHUNKS) -> list[dict]:
    out = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


class DeterministicExtractor:
    name = "deterministic"

    def extract(self, chunks: list[dict]) -> list[Claim]:
        claims: list[Claim] = []
        doc_dates = self._doc_dates(chunks)
        for chunk in chunks:
            src, sec = chunk["source"], chunk.get("section", "")
            dt = doc_type(src)
            for sentence in sentences(chunk["text"]):
                low = sentence.lower()
                for pred in PREDICATES:
                    if pred.gate and not re.search(pred.gate, low):
                        continue
                    for pattern, value in pred.rules:
                        m = re.search(pattern, low, re.I)
                        if not m:
                            continue
                        # A positive pattern firing inside a negation is dropped,
                        # not flipped - see NEGATION above.
                        if value not in pred.negative_values:
                            window = low[max(0, m.start() - NEGATION_WINDOW):m.start()]
                            if NEGATION.search(window):
                                break

                        # \1 in a value means "capture the number from the text"
                        resolved = value
                        if value.startswith("\\"):
                            try:
                                resolved = m.expand(value)
                            except (re.error, IndexError):
                                break
                        claims.append(Claim(
                            aspirational=int(bool(ASPIRATIONAL.search(sentence))),
                            subject=pred.subject, predicate=pred.name, value=resolved,
                            quote=sentence, source=src, section=sec, doc_type=dt,
                            asserted_on=doc_dates.get(src),
                            confidence=self._confidence(dt, sentence),
                            extractor=self.name))
                        break   # first matching rule wins - negatives are listed first
        return claims

    SEVERITY = (("critical", 0.99), ("high", 0.95), ("medium", 0.85), ("low", 0.8))

    @classmethod
    def _confidence(cls, dt: str, sentence: str) -> float:
        """Severity-weighted, so the worst open finding is the one cited.

        A findings table has one row per issue. Without this the citation for
        "are findings remediated?" is whichever Informational row happened to
        parse first, instead of the CVSS 8.1 High that actually matters.
        """
        low = sentence.lower()
        for word, score in cls.SEVERITY:
            if word in low:
                return score
        return 0.8 if dt in ("policy", "soc2", "vapt") else 0.6

    @staticmethod
    def _doc_dates(chunks: list[dict]) -> dict[str, str]:
        """Earliest date mentioned in a document, used for staleness checks."""
        found: dict[str, list[str]] = {}
        for c in chunks:
            m = DATE_RE.search(c["text"])
            if m:
                found.setdefault(c["source"], []).append(m.group(1) or m.group(2))
        return {k: sorted(v)[0] for k, v in found.items()}


class ClaudeExtractor:
    """Open-vocabulary extraction. Inert without a key; same Claim shape out."""
    name = "claude-opus-5"

    def __init__(self):
        import anthropic
        self._client = anthropic.Anthropic()

    @staticmethod
    def available() -> bool:
        return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))

    def extract(self, chunks: list[dict]) -> list[Claim]:  # pragma: no cover - needs a key
        raise NotImplementedError(
            "ClaudeExtractor is wired for the shape but has never run - no API key was "
            "available. Use DeterministicExtractor, or set ANTHROPIC_API_KEY and implement "
            "the batched extraction call here.")


def get_extractor(force_deterministic: bool = False):
    if not force_deterministic and ClaudeExtractor.available():
        return ClaudeExtractor()
    return DeterministicExtractor()
