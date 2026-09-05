"""Track A (Corpus), output 2 of 2: build seed/question_cards.json.

One card per question, generated once offline, per the corpus contract in
docs/profile_schema.md:

    {"question_id", "topic", "question", "keywords", "acronym_expansions",
     "expected_doc_types", "expected_answer_shape"}

`topic` and `question` are read live from the questionnaire so the cards can
never drift from the sheet. The curated part - keywords, which acronyms matter,
which documents should hold the answer, and the shape of the answer - lives in
CARDS below, keyed by question id.

`expected_doc_types` uses this controlled vocabulary, which maps onto the files
actually chunked into state/chunks.jsonl:

    policy     Files By Regodit/2. Company policies/*
    soc2       Regodit AI_SOC2_Type_II_Report_Test.docx
    vapt       VAPT Report 01.docx
    sdlc       Secure Development Lifecycle Document 01.docx
    bcdr       BCP_DR_Plan_Solsphere.docx
    inventory  Asset_Inventory_Regodit.xlsx, Access_Review_Records.xlsx
    contract   Master Services Agreement.docx, Employment Contract 01.docx
    diagram    network/architecture diagrams (present as images/PDF, NOT chunked)

An EMPTY expected_doc_types is meaningful, not missing: it marks a question that
no company document can answer because it is about *this specific engagement*
("will you need physical access to our sites?"). The engine should route those
straight to the user instead of burning a retrieval pass on them.
"""
from __future__ import annotations

import json
from pathlib import Path

import openpyxl

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE = (
    REPO_ROOT
    / "Files By Regodit"
    / "1. Sample_Vendor questionnaire"
    / "Regodit_Comprehensive_Vendor_Security_Questionnaire_Clean.xlsx"
)
SHEET_NAME = "Vendor Security Responses"
OUT_PATH = REPO_ROOT / "seed" / "question_cards.json"

ACRONYMS = {
    "AES": "Advanced Encryption Standard",
    "AV": "antivirus",
    "BCP": "business continuity plan",
    "BIA": "business impact analysis",
    "CCPA": "California Consumer Privacy Act",
    "CISO": "chief information security officer",
    "DPA": "data processing agreement",
    "DNS": "domain name system",
    "DR": "disaster recovery",
    "EDR": "endpoint detection and response",
    "GDPR": "General Data Protection Regulation",
    "IAM": "identity and access management",
    "IR": "incident response",
    "IRP": "incident response plan",
    "ISMS": "information security management system",
    "IT": "information technology",
    "MFA": "multi-factor authentication",
    "MSSP": "managed security service provider",
    "NIST": "National Institute of Standards and Technology",
    "OTP": "one-time password",
    "OWASP": "Open Worldwide Application Security Project",
    "PHI": "protected health information",
    "PI": "personal information",
    "PII": "personally identifiable information",
    "RBAC": "role-based access control",
    "RPO": "recovery point objective",
    "RTO": "recovery time objective",
    "SAML": "Security Assertion Markup Language",
    "SBOM": "software bill of materials",
    "SDLC": "secure development lifecycle",
    "SLA": "service level agreement",
    "SOC 2": "System and Organization Controls 2",
    "SSL": "Secure Sockets Layer",
    "SSO": "single sign-on",
    "TLS": "Transport Layer Security",
    "TPRM": "third-party risk management",
    "VAPT": "vulnerability assessment and penetration testing",
}

# question_id -> (answer_shape, expected_doc_types, keywords, acronyms)
CARDS: dict[int, tuple[str, list[str], list[str], list[str]]] = {
    # -- Governance ---------------------------------------------------------
    1:  ("bool", ["policy", "soc2"], ["information security program", "information security policy", "security governance", "programme established", "overall accountability"], ["ISMS", "CISO"]),
    2:  ("bool", ["policy"], ["published policies", "standards and procedures", "policy set", "access control policy", "data classification policy", "integration with other policies"], ["ISMS"]),
    3:  ("bool", ["policy"], ["public information security policy", "publicly available", "external website", "published externally"], []),
    4:  ("bool", ["policy", "contract"], ["role descriptions", "roles and responsibilities", "job description", "security responsibilities", "segregation of duties"], ["CISO"]),
    5:  ("bool", ["policy", "soc2"], ["oversight", "escalation to leadership", "governance", "reported to founders", "acting CISO", "chief technology officer"], ["CISO"]),
    # -- Third-Party Risk Management ---------------------------------------
    6:  ("bool", [], ["contractors", "sub-contractors", "subcontractors", "engagement"], []),
    7:  ("bool", ["policy"], ["third-party risk management", "vendor risk management", "vendor due diligence", "supplier risk"], ["TPRM"]),
    8:  ("text", ["policy"], ["third-party risk management policy", "vendor risk management policy", "attach policy document"], ["TPRM"]),
    9:  ("bool", ["policy", "soc2"], ["supply chain", "supply chain protections", "subcontractors", "agreements with third parties", "fourth party", "sub-supplier", "security requirements flow"], ["SBOM", "TPRM"]),
    10: ("bool", ["policy", "contract"], ["contractual clauses", "flow down", "adherence to security standards", "data privacy clauses", "subcontractors and suppliers", "confidentiality obligations"], ["DPA", "TPRM"]),
    # -- Security Awareness & Training -------------------------------------
    11: ("bool", ["policy", "soc2"], ["security awareness training", "onboarding", "annually", "contractors", "training completion"], []),
    12: ("enum", ["policy", "soc2"], ["training frequency", "how often trained", "annual training", "onboarding and annually"], []),
    13: ("bool", ["policy"], ["role based training", "role-specific training", "targeted training", "annually"], []),
    # -- Privacy ------------------------------------------------------------
    14: ("bool", ["policy", "soc2"], ["privacy program", "privacy controls", "data protection", "chief privacy officer"], ["GDPR", "CCPA", "PII"]),
    15: ("bool", [], ["sensitive data access", "personal data", "engagement"], ["PII", "PI", "PHI"]),
    16: ("text", ["policy"], ["data retention schedule", "retention period", "secure disposal", "destruction", "sanitization"], []),
    17: ("bool", ["policy"], ["privacy policy", "privacy notice", "policy URL"], ["GDPR"]),
    18: ("bool", ["policy", "contract"], ["privacy requirements", "contractors and service providers", "contractual agreements", "documented responsibilities", "confidential information", "proprietary information"], ["DPA"]),
    # -- Data Security ------------------------------------------------------
    19: ("bool", ["policy", "soc2"], ["data residency", "outside the United States", "offshore", "storage location", "cloud region"], []),
    20: ("bool", ["policy"], ["encryption at rest", "data-at-rest", "AES-256", "encrypted storage"], ["AES"]),
    21: ("text", ["policy"], ["encryption in transit", "data-in-transit", "TLS", "encryption protocols", "cipher"], ["TLS", "SSL"]),
    22: ("enum", ["policy", "soc2"], ["on site", "data center", "third party", "cloud provider", "hosting"], []),
    23: ("bool", ["policy"], ["data retention policy", "secure disposal", "destruction of information"], []),
    24: ("bool", ["policy", "diagram"], ["data flow diagram", "data flow", "how data flows", "architecture diagram", "network architecture", "network segmentation"], []),
    # -- Physical Security --------------------------------------------------
    25: ("bool", ["policy"], ["physical security", "premises", "office access", "remote-first", "clear desk"], []),
    26: ("bool", [], ["physical access", "client locations", "onsite", "engagement"], []),
    27: ("bool", [], ["visitor management", "acknowledge expectations"], []),
    28: ("bool", ["policy", "inventory"], ["asset tracking", "assets brought onsite", "asset register", "equipment"], []),
    29: ("bool", ["policy"], ["data protection policy", "physical safeguards", "device security", "encrypted devices", "laptop"], []),
    # -- Web Application Security ------------------------------------------
    30: ("bool", [], ["web application provided", "engagement"], []),
    31: ("text", ["soc2"], ["web application name", "product name", "platform"], []),
    32: ("text", ["soc2"], ["application purpose", "function of the application", "company overview", "core functions", "business model"], []),
    33: ("text", ["policy", "vapt"], ["report vulnerabilities", "vulnerability disclosure", "responsible disclosure", "security contact"], ["VAPT"]),
    34: ("bool", ["vapt", "policy"], ["SSL certificate", "TLS certificate", "HTTPS", "certificate authority"], ["SSL", "TLS"]),
    35: ("bool", ["soc2", "policy"], ["single sign-on", "SSO", "SAML", "identity provider", "federated login"], ["SSO", "SAML"]),
    # -- Secure Coding ------------------------------------------------------
    36: ("bool", ["sdlc", "policy"], ["secure development", "secure development lifecycle", "change management", "peer review", "pull request"], ["SDLC"]),
    37: ("bool", ["sdlc", "policy"], ["secure coding principles", "detailed logging", "encrypted credentials", "secrets management", "input validation"], ["OWASP", "SDLC"]),
    # -- Vulnerability Management ------------------------------------------
    38: ("bool", ["vapt", "policy"], ["internal vulnerability scan", "vulnerability scanning", "scanning tools"], ["VAPT"]),
    39: ("enum", ["policy", "vapt"], ["scan cadence", "how often scanned", "quarterly", "annually", "frequency of scanning"], []),
    40: ("number+unit", ["policy"], ["remediation timeline", "critical and high", "patch within days", "severity SLA", "patching deadlines"], ["SLA"]),
    # -- Business Continuity & Disaster Recovery ---------------------------
    41: ("text", ["bcdr", "policy"], ["disaster recovery", "backups", "daily backup", "restore testing", "recovery objectives"], ["RTO", "RPO", "BCP", "DR"]),
    42: ("text", ["bcdr", "policy"], ["business continuity policy", "BC/DR policy", "disaster recovery plan"], ["BCP", "DR"]),
    # -- Incident Response --------------------------------------------------
    43: ("bool", ["policy", "soc2"], ["record of security events", "logging and monitoring", "audit logs", "log retention", "event records"], []),
    44: ("bool", ["policy"], ["wireless network", "Wi-Fi security", "network monitoring", "remote-first"], []),
    45: ("text", ["policy"], ["incident response plan", "incident management", "containment", "response lifecycle", "severity"], ["IR", "IRP"]),
    46: ("enum", ["policy"], ["incident response testing", "tabletop exercise", "plan tested", "test frequency"], ["IRP"]),
    47: ("bool", ["policy", "contract"], ["notification to third parties", "breach notification", "prompt notice", "notify customers", "communication plan"], []),
    48: ("bool", ["soc2", "vapt", "policy"], ["security event history", "past breach", "last five years", "incidents recorded"], []),
    49: ("bool", ["policy", "sdlc", "contract"], ["outsource security functions", "outsourced services", "outsourced development", "managed security provider", "third-party providers", "oversight of critical vendors"], ["MSSP"]),
    # -- Network & Endpoint Security ---------------------------------------
    50: ("text", ["policy"], ["antivirus", "anti-malware", "endpoint protection", "built-in protections", "malware defence"], ["AV", "EDR"]),
    51: ("bool", [], ["accessing client network", "network access", "engagement"], []),
    # Q52 has no question text in the source workbook (cell B67 holds the
    # number 52.0). Left deliberately unkeyworded so it routes to the user.
    52: ("text", [], [], []),
    53: ("list", [], ["authorized personnel", "names and email addresses", "access list", "engagement"], []),
    54: ("text", ["diagram", "policy"], ["network architecture diagram", "endpoint protection", "firewall", "DNS security", "network segmentation"], ["DNS"]),
    # -- Asset Management ---------------------------------------------------
    55: ("bool", ["inventory", "policy"], ["asset inventory", "IT assets", "software inventory", "asset register", "serial number"], ["IT"]),
    56: ("bool", ["policy", "soc2"], ["identity and access controls", "access management", "authentication", "provisioning"], ["IAM", "MFA"]),
    57: ("bool", ["policy"], ["role-based access control", "access based on role", "least privilege", "role assignment"], ["RBAC"]),
    58: ("bool", ["policy", "inventory"], ["periodic access review", "user access review", "revoke access", "privilege review", "recertification"], []),
    59: ("enum", ["policy", "inventory"], ["access review cadence", "review frequency", "quarterly", "annually"], []),
    60: ("bool", ["policy"], ["replay-resistant authentication", "multi-factor authentication", "one-time password", "MFA required"], ["MFA", "OTP"]),
    61: ("bool", ["policy"], ["NIST compliant", "external authenticators", "authenticator assurance", "NIST 800-63"], ["NIST"]),
    62: ("bool", ["policy"], ["least privilege", "minimum necessary access", "privilege restriction"], ["RBAC"]),
    # -- Risk Assessment ----------------------------------------------------
    63: ("bool", ["policy", "soc2"], ["risk assessment", "at least annually", "annual risk assessment", "risk register"], []),
    64: ("text", ["policy", "inventory"], ["critical assets", "asset criticality", "prioritization", "business impact", "risk identification"], ["BIA"]),
    65: ("bool", ["vapt", "policy"], ["penetration testing", "pen test", "annual penetration test", "third-party assessment"], ["VAPT"]),
    66: ("bool", ["vapt"], ["remediated findings", "retest", "closed findings", "remediation status"], ["VAPT"]),
}


def read_questions() -> list[tuple[int, str, str]]:
    """Return [(question_id, topic, question_text)] straight from the workbook."""
    sheet = openpyxl.load_workbook(SOURCE, data_only=True)[SHEET_NAME]
    out: list[tuple[int, str, str]] = []
    topic = ""
    for row in range(1, sheet.max_row + 1):
        a = sheet.cell(row, 1).value
        b = sheet.cell(row, 2).value
        if a == "Topic":
            topic = " ".join(str(b).split()) if b else ""
        elif isinstance(a, (int, float)) and not isinstance(a, bool):
            out.append((int(a), topic, " ".join(str(b).split()) if b is not None else ""))
    return out


def main() -> int:
    questions = read_questions()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    cards = []
    missing = []
    for qid, topic, text in questions:
        if qid not in CARDS:
            missing.append(qid)
            shape, doc_types, keywords, acronyms = "text", [], [], []
        else:
            shape, doc_types, keywords, acronyms = CARDS[qid]

        cards.append(
            {
                "question_id": str(qid),
                "topic": topic,
                "question": text,
                "keywords": keywords,
                "acronym_expansions": {a: ACRONYMS[a] for a in acronyms if a in ACRONYMS},
                "expected_doc_types": doc_types,
                "expected_answer_shape": shape,
            }
        )

    OUT_PATH.write_text(json.dumps(cards, indent=2, ensure_ascii=False) + "\n")

    print(f"Wrote {OUT_PATH.relative_to(REPO_ROOT)}  ({len(cards)} cards)")
    if missing:
        print(f"  WARNING: no curated card for question id(s) {missing}; defaulted to text/no-keywords")
    unknown_ids = sorted(set(CARDS) - {q for q, _, _ in questions})
    if unknown_ids:
        print(f"  WARNING: CARDS has id(s) not in the sheet: {unknown_ids}")

    shapes: dict[str, int] = {}
    for c in cards:
        shapes[c["expected_answer_shape"]] = shapes.get(c["expected_answer_shape"], 0) + 1
    print("  shapes:", ", ".join(f"{k}={v}" for k, v in sorted(shapes.items())))
    print(f"  user-only (no expected docs): {sum(1 for c in cards if not c['expected_doc_types'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
