"""Build a FALLBACK corpus so Track B can build/test before Track A (Niked) delivers.

Writes  state/chunks.stub.jsonl  and  seed/question_cards.stub.json.
These are deliberately NOT the contract paths (state/chunks.jsonl,
seed/question_cards.json) — those are Track A's owned files. agent/corpus.py
prefers the real files and only falls back to these. Delete-safe.
"""
import json, pathlib, re, warnings
warnings.filterwarnings("ignore")
import docx, openpyxl

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS = ROOT / "Files By Regodit"
MIN_W, MAX_W = 60, 400


MOJIBAKE = ("â€™", "â€œ", "â€\x9d", "â€”", "â€“", "Â ", "â€˜")


def fix_mojibake(text: str) -> str:
    """Repair UTF-8-read-as-cp1252 damage present in the source documents.

    "applicationâ€™s" is in Regodit's own VAPT report, not something we introduce.
    Repairing at ingest keeps chunk text and quoted evidence identical, so the
    verbatim quote check still holds — and the exported questionnaire is clean.
    """
    if not any(m in text for m in MOJIBAKE):
        return text
    try:
        return text.encode("cp1252", errors="strict").decode("utf-8", errors="strict")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def _docx_blocks(path):
    d = docx.Document(path)
    section = "Preamble"
    for p in d.paragraphs:
        t = fix_mojibake(" ".join(p.text.split()))
        if not t:
            continue
        if p.style.name.lower().startswith(("heading", "title")) or (
            len(t) < 80 and re.match(r"^\d+(\.\d+)*[.)]?\s+\S", t)
        ):
            section = t
        yield section, t
    for ti, tb in enumerate(d.tables):
        rows = [fix_mojibake(" | ".join(" ".join(c.text.split()) for c in r.cells)) for r in tb.rows]
        rows = [r for r in rows if r.strip(" |")]
        if rows:
            yield f"Table {ti + 1}", "\n".join(rows)


def _xlsx_blocks(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    for ws in wb:
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
            if cells:
                rows.append(" | ".join(cells))
        if rows:
            yield f"Sheet: {ws.title}", "\n".join(rows)


def _split_block(text, limit=MAX_W):
    """Hard-split an oversized block on line then sentence boundaries.

    Without this, a big docx table becomes one atomic chunk — the SOC 2 control
    matrix came out as a single 6,930-word chunk, which breaks the 200-400 word
    contract, buries its own keywords in BM25's length normalisation, and makes
    any quote drawn from it useless as evidence.
    """
    units = text.split("\n") if "\n" in text else re.split(r"(?<=[.!?])\s+", text)
    out, buf, n = [], [], 0
    for u in units:
        w = len(u.split())
        if n + w > limit and buf:
            out.append("\n".join(buf)); buf, n = [], 0
        buf.append(u); n += w
    if buf:
        out.append("\n".join(buf))
    return [o for o in out if o.strip()]


def chunks():
    out = []
    for path in sorted(DOCS.rglob("*")):
        if path.name.startswith("~$") or "Sample_Vendor questionnaire" in str(path):
            continue
        if path.suffix.lower() == ".docx":
            blocks = _docx_blocks(path)
        elif path.suffix.lower() == ".xlsx":
            blocks = _xlsx_blocks(path)
        else:
            continue
        buf, buf_sec = [], None

        def flush():
            if not buf:
                return
            joined = "\n".join(buf)
            for piece in _split_block(joined):
                out.append({"source": path.name, "section": buf_sec or "Body", "text": piece})

        for section, text in blocks:
            if buf_sec is None:
                buf_sec = section
            words = sum(len(b.split()) for b in buf)
            if section != buf_sec and words >= MIN_W:
                flush(); buf, buf_sec = [], section
            elif words + len(text.split()) > MAX_W and buf:
                flush(); buf, buf_sec = [], section
            buf.append(text)
        flush()
    return out


# Questionnaire vocabulary rarely matches policy vocabulary. These expansions are
# what Track A's real cards are meant to carry; this is the stub's version.
SHAPE_RULES = [
    # order matters: most specific shape first, generic prose last
    (r"cadence|how often|how frequently|at what interval", "enum"),
    (r"^(please )?list( out)?\b|list out all|provide a list", "list"),
    (r"timelines?|how many|how long|number of|retention period", "number+unit"),
    (r"^(what|how|on what|describe|please (provide|submit|attach)|why)\b", "text"),
    (r"^(do|does|is|are|will|have|has|can|did|would|should)\b", "bool"),
]

STOP = set("""a an the do does is are will have has can did you your our we they this that these those
in on at to of for and or with any all as be been by if it its from into not no other than then there
what which who whom whose how why when where organization organizations company companies place using
use used provide provided please list out including include includes""".split())

ACRONYMS = {"MFA": "multi-factor authentication", "SSO": "single sign-on", "BC/DR": "business continuity disaster recovery",
            "DR": "disaster recovery", "IR": "incident response", "PII": "personally identifiable information",
            "PHI": "protected health information", "SSL": "secure sockets layer", "TLS": "transport layer security",
            "OTP": "one-time password", "VAPT": "vulnerability assessment penetration testing",
            "RBAC": "role-based access control", "SLA": "service level agreement", "IT": "information technology",
            "SaaS": "software as a service", "SOC": "service organization control", "NIST": "national institute of standards and technology"}


SYNONYMS = {
    "remediated": ["open", "closed", "resolved", "fixed", "status", "finding", "exception"],
    "penetration": ["vapt", "pentest", "vulnerability assessment", "security testing"],
    "findings": ["vulnerability", "severity", "critical", "high", "cvss", "open"],
    "backups": ["backup", "restore", "recovery", "rto", "rpo", "region", "failover"],
    "disaster": ["dr", "resilience", "continuity", "region", "failover", "zonal"],
    "authenticators": ["password", "mfa", "nist", "800-63b", "rotation", "complexity"],
    "compliant": ["nist", "standard", "requirement"],
    "reviews": ["review", "recertification", "privileges", "entitlement"],
    "cadence": ["annually", "quarterly", "frequency", "periodic"],
    "training": ["awareness", "onboarding", "annual"],
    "encryption": ["aes", "tls", "at rest", "in transit", "cryptography"],
    "retention": ["disposal", "deletion", "retain", "schedule"],
    "incident": ["breach", "sev", "response", "irt", "notification"],
    "assets": ["inventory", "asset", "hardware", "software"],
    "scans": ["scanning", "vulnerability", "dependabot", "automated"],
}


def shape_for(q):
    ql = q.lower().strip()
    for pat, shape in SHAPE_RULES:
        if re.search(pat, ql):
            return shape
    return "text"


def cards():
    qs = json.loads((ROOT / "tools/_questions.json").read_text())
    out = []
    for q in qs:
        words = [w for w in re.findall(r"[a-zA-Z][a-zA-Z0-9-]+", q["question"].lower()) if w not in STOP and len(w) > 2]
        kw = words + [w.lower() for w in q["topic"].split() if w.lower() not in STOP]
        for word in list(words):
            kw += SYNONYMS.get(word, [])
        kw = list(dict.fromkeys(kw))
        expansions = {a: e for a, e in ACRONYMS.items() if a.lower() in q["question"].lower().split() or a in q["question"]}
        out.append({**q, "keywords": kw, "acronym_expansions": expansions,
                    "expected_doc_types": ["policy", "soc2", "vapt", "contract", "infra"],
                    "expected_answer_shape": shape_for(q["question"])})
    return out


if __name__ == "__main__":
    (ROOT / "seed").mkdir(exist_ok=True)
    ch = chunks()
    with (ROOT / "state/chunks.stub.jsonl").open("w") as f:
        for c in ch:
            f.write(json.dumps(c) + "\n")
    cs = cards()
    (ROOT / "seed/question_cards.stub.json").write_text(json.dumps(cs, indent=2))
    from collections import Counter
    print(f"chunks: {len(ch)} from {len(set(c['source'] for c in ch))} docs")
    print(f"cards : {len(cs)}  shapes={dict(Counter(c['expected_answer_shape'] for c in cs))}")
