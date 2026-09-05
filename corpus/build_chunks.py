"""Track A (Corpus), output 1 of 2: build state/chunks.jsonl.

Reads every evidence file under "Files By Regodit/" - .docx, .xlsx, .pdf and
.png - and emits one JSON object per line, per the corpus contract in
docs/profile_schema.md:

    {"source": "<filename>", "section": "<heading or paragraph ref>", "text": "..."}

Chunks target 200-400 words so a retrieved chunk is small enough to quote
directly into the questionnaire's evidence column.

Two things about these documents drive the design:

  * Most policy files carry NO heading styles. Their section headings are bold
    `normal` paragraphs numbered "N. Title" - and those are exactly the section
    refs already used in state/profile.json ("2. Roles and Responsibilities").
    So headings are detected structurally, not just by style name.
  * Real content lives in tables (incident severity matrices, HR on/offboarding
    checklists, asset inventories). python-docx exposes tables detached from the
    paragraph flow, so we walk the XML body in document order instead and keep
    each table attached to the section it appears under.

Non-extractable files are covered too, so a question can cite them instead of
silently missing them:

  * network_architecture_diagrams.pdf has a real text layer and is extracted
    normally.
  * Solsphere W-9.pdf was produced by "Microsoft: Print To PDF" with every glyph
    converted to vector outlines - 5,849 curve objects and zero text objects, so
    no extractor can read it. Its content comes from ASSET_NOTES below.
  * The two .png diagrams have no text at all, so they also come from ASSET_NOTES.

ASSET_NOTES entries were written by looking at the rendered pages/images and are
transcriptions, NOT verbatim document text. Every one of them is prefixed with a
[Transcribed from ...] marker so the exporter never presents one as a quotation.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import openpyxl
from docx import Document
from pypdf import PdfReader
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE_ROOT = REPO_ROOT / "Files By Regodit"
OUT_PATH = REPO_ROOT / "state" / "chunks.jsonl"

SUFFIXES = (".docx", ".xlsx", ".pdf", ".png")

# "1. Sample_Vendor questionnaire" holds the questionnaire we are FILLING IN, not
# evidence about the company. Chunking it would put all 66 question sentences
# into the retrieval index, where they outrank the policies that actually answer
# them - BM25 scores a question highest against a verbatim copy of itself. It is
# excluded for that reason alone; flip this to True to index it anyway.
INCLUDE_QUESTIONNAIRE = False
QUESTIONNAIRE_DIR = "1. Sample_Vendor questionnaire"

MAX_WORDS = 400
MIN_WORDS = 200

# "1." / "4.2" / "10.1.3" followed by a title
NUMBERED_HEADING = re.compile(r"^\d+(\.\d+)*\.?\s+\S")


def words(text: str) -> int:
    return len(text.split())


def clean(text) -> str:
    return " ".join(str(text).split()) if text is not None else ""


# --------------------------------------------------------------------------
# docx
# --------------------------------------------------------------------------
def iter_body(doc: DocxDocument):
    """Yield Paragraph and Table objects in true document order."""
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


def is_heading(para: Paragraph) -> bool:
    text = para.text.strip()
    if not text or len(text) > 120:
        return False

    style = (para.style.name or "").lower()
    if style.startswith("heading") or style in ("title", "toc heading"):
        return True

    # Bold-only-run paragraphs and numbered short lines act as headings in the
    # policy docs, which are styled entirely as `normal`.
    runs = [r for r in para.runs if r.text.strip()]
    all_bold = bool(runs) and all(r.bold for r in runs)
    short = words(text) <= 14

    if all_bold and short:
        return True
    if NUMBERED_HEADING.match(text) and short and (all_bold or text[-1] not in ".;,"):
        return True
    return False


def table_to_text(table: Table) -> str:
    """Render a table as one line per row, header-labelled so a quote stands alone."""
    rows = []
    for row in table.rows:
        cells = [clean(c.text) for c in row.cells]
        # collapse the horizontal-merge duplicates python-docx reports
        deduped = [c for i, c in enumerate(cells) if i == 0 or c != cells[i - 1]]
        if any(deduped):
            rows.append(deduped)
    if not rows:
        return ""

    header, body = rows[0], rows[1:]
    # A 2-column table is almost always key/value metadata; render it as such.
    if not body or all(len(r) <= 2 for r in rows):
        return "\n".join(" - ".join(r) for r in rows)

    lines = [" | ".join(header)]
    for row in body:
        pairs = [f"{header[i]}: {v}" for i, v in enumerate(row) if i < len(header) and v]
        lines.append("; ".join(pairs) if pairs else " | ".join(row))
    return "\n".join(lines)


def read_docx_blocks(path: Path) -> list[tuple[str, str]]:
    """Return [(section, text_block)] in document order."""
    doc = Document(path)
    blocks: list[tuple[str, str]] = []
    section = "Preamble"
    table_n = 0

    for item in iter_body(doc):
        if isinstance(item, Paragraph):
            text = clean(item.text)
            if not text:
                continue
            if is_heading(item):
                section = text
                table_n = 0
                continue
            blocks.append((section, text))
        else:
            table_n += 1
            text = table_to_text(item)
            if text:
                suffix = f" (table {table_n})" if table_n > 1 else " (table)"
                blocks.append((section + suffix, text))
    return blocks


# --------------------------------------------------------------------------
# xlsx
# --------------------------------------------------------------------------
def read_xlsx_blocks(path: Path) -> list[tuple[str, str]]:
    """Each sheet becomes header-labelled row lines under a 'Sheet: <name>' section."""
    workbook = openpyxl.load_workbook(path, data_only=True)
    blocks: list[tuple[str, str]] = []

    for name in workbook.sheetnames:
        sheet = workbook[name]
        rows = [
            [clean(v) for v in row]
            for row in sheet.iter_rows(values_only=True)
            if any(v not in (None, "") for v in row)
        ]
        if not rows:
            continue

        section = f"Sheet: {name}"
        # The widest early row is the header; rows above it are titles/metadata.
        widths = [sum(1 for v in r if v) for r in rows[:6]]
        h = widths.index(max(widths)) if widths else 0
        if max(widths, default=0) < 2:
            blocks.append((section, "\n".join(" ".join(v for v in r if v) for r in rows)))
            continue

        header = [v for v in rows[h] if v]
        for r in rows[:h]:
            line = " ".join(v for v in r if v)
            if line:
                blocks.append((section, line))
        # Each row line is already self-labelling ("Asset Type: Laptop; ..."),
        # so the section ref stays just the sheet name rather than repeating
        # the whole header row into the evidence column.
        for row in rows[h + 1:]:
            pairs = [f"{header[i]}: {v}" for i, v in enumerate(row) if i < len(header) and v]
            if pairs:
                blocks.append((section, "; ".join(pairs)))
    return blocks


# --------------------------------------------------------------------------
# pdf
# --------------------------------------------------------------------------
def read_pdf_blocks(path: Path) -> list[tuple[str, str]]:
    """One block per page. Falls back to ASSET_NOTES if there is no text layer."""
    reader = PdfReader(path)
    blocks: list[tuple[str, str]] = []
    for i, page in enumerate(reader.pages, start=1):
        text = clean(page.extract_text() or "")
        if text:
            blocks.append((f"Page {i}", text))
    if not blocks:
        return asset_notes(path, reason="no extractable text layer")
    return blocks


# --------------------------------------------------------------------------
# images and other non-extractable assets
# --------------------------------------------------------------------------
# Written by opening the rendered page / image and describing what is on it.
# These are TRANSCRIPTIONS, not verbatim document text - hence the marker prefix
# on every one, so a chunk from here can never be mistaken for a quotation.
ASSET_NOTES: dict[str, list[tuple[str, str]]] = {
    "Solsphere W-9.pdf": [
        (
            "Page 1 - Form W-9 entries",
            "[Transcribed from the rendered PDF page; this file has no text layer, so this is "
            "not verbatim extracted text.] IRS Form W-9 (Rev. March 2024), Request for Taxpayer "
            "Identification Number and Certification. Line 1, name of entity: Solsphere AI Inc. "
            "Line 2, business name / disregarded entity name: blank. Line 3a, federal tax "
            "classification: the 'C corporation' box is checked. Line 4, exemption codes: blank. "
            "Line 5, street address: blank. Line 6, city, state and ZIP code: Dover, Delaware 19901. "
            "Line 7, account numbers: blank. Part I, Taxpayer Identification Number: both the social "
            "security number and the employer identification number (EIN) boxes are EMPTY - no TIN "
            "is supplied on this form. Part II, Certification: the signature and date fields are "
            "BLANK, so the form as filed is unsigned. Document properties give the author as "
            "priyanka choudhury and a creation date of 4 September 2026.",
        ),
        (
            "Pages 2-6 - IRS instructions",
            "[Transcribed summary, not verbatim text.] Pages 2 through 6 are the standard "
            "unmodified IRS General Instructions for Form W-9 (purpose of form, backup withholding, "
            "TIN guidance, FATCA reporting codes, privacy act notice). They are IRS boilerplate and "
            "contain no information specific to Solsphere AI Inc or Regodit.",
        ),
    ],
    "network-segmentation-diagram.png": [
        (
            "Figure - network segmentation and data flow",
            "[Transcribed from the diagram image; this file contains no extractable text.] "
            "Flow diagram titled network segmentation and data flow. Users / clients send traffic to "
            "a CDN + WAF layer labelled 'TLS termination, DDoS filtering'. That layer feeds into a VPC "
            "labelled 'Isolated network, multi-AZ'. Inside the VPC, a Public subnet holds a "
            "'Load balancer (TLS termination)'. Below the public subnet a dashed boundary is annotated "
            "'Security groups enforce isolation', separating it from two tiers: an Application tier "
            "('App servers, API, IAM/SSO') and a Data tier ('Isolated; encrypted at rest'). The load "
            "balancer connects down to the application tier, and the application tier connects across "
            "to the data tier; there is no direct path from the public subnet to the data tier. "
            "CAVEAT: the companion file network_architecture_diagrams.pdf states these are "
            "illustrative reference templates, and that for an actual SOC 2 engagement the diagram "
            "must match the real configuration. Do not cite this as evidence of the deployed "
            "configuration without confirming it with the vendor.",
        ),
    ],
    "admin-access-logging-diagram.png": [
        (
            "Figure - administrative access and logging",
            "[Transcribed from the diagram image; this file contains no extractable text.] "
            "Flow diagram titled administrative access and logging. An Admin / engineer reaches a "
            "VPN gateway over a connection labelled 'MFA-verified login'. The VPN gateway is annotated "
            "'Enforces MFA, IP allow-list'. It leads to a Bastion host annotated 'Audited, ephemeral "
            "SSH access', which in turn leads to the Production environment ('App + data tiers (VPC)'). "
            "The production environment feeds a Centralized logging box annotated 'SIEM, alerting, "
            "retention'. All administrative access therefore passes through MFA at the VPN and an "
            "audited bastion before reaching production. "
            "CAVEAT: the companion file network_architecture_diagrams.pdf states these are "
            "illustrative reference templates, and that for an actual SOC 2 engagement the diagram "
            "must match the real configuration. Do not cite this as evidence of the deployed "
            "configuration without confirming it with the vendor.",
        ),
    ],
}


def asset_notes(path: Path, reason: str) -> list[tuple[str, str]]:
    """Curated content for a file nothing can parse, or a bare existence marker."""
    notes = ASSET_NOTES.get(path.name)
    if notes:
        return list(notes)
    print(f"[corpus] {path.name}: {reason} and no ASSET_NOTES entry - indexing existence only", file=sys.stderr)
    return [
        (
            "File reference",
            f"[No extractable content.] The file {path.name} exists in the evidence set "
            f"({path.parent.name}) but {reason}. It can be cited by name as supporting "
            f"material; its contents have not been read into the corpus.",
        )
    ]


def read_image_blocks(path: Path) -> list[tuple[str, str]]:
    return asset_notes(path, reason="images carry no extractable text")


# --------------------------------------------------------------------------
# packing blocks into 200-400 word chunks
# --------------------------------------------------------------------------
def pack(blocks: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Greedily fill chunks to MAX_WORDS, labelling each with the sections it spans."""
    chunks: list[tuple[str, str]] = []
    buf: list[str] = []
    buf_sections: list[str] = []
    buf_words = 0
    part_counter: dict[str, int] = {}

    def label() -> str:
        # This string is written verbatim into the questionnaire's evidence
        # column, so it has to read like a section reference a human would
        # write. A chunk spanning several short sections is labelled as a
        # range ("5. Access Control -> 7. Awareness Training"), never as a
        # pile-up of every heading it touched.
        uniq = list(dict.fromkeys(buf_sections))
        base = uniq[0] if len(uniq) == 1 else f"{uniq[0]} -> {uniq[-1]}"
        part_counter[base] = part_counter.get(base, 0) + 1
        n = part_counter[base]
        return f"{base} (part {n})" if n > 1 else base

    def flush() -> None:
        nonlocal buf, buf_sections, buf_words
        if buf:
            chunks.append((label(), "\n".join(buf)))
        buf, buf_sections, buf_words = [], [], 0

    for section, text in blocks:
        n = words(text)

        # A single block longer than MAX_WORDS is split on sentence boundaries.
        if n > MAX_WORDS:
            flush()
            sentences = re.split(r"(?<=[.;:!?])\s+", text)
            cur: list[str] = []
            cur_n = 0
            for s in sentences:
                sn = words(s)
                if cur and cur_n + sn > MAX_WORDS:
                    buf, buf_sections, buf_words = [" ".join(cur)], [section], cur_n
                    flush()
                    cur, cur_n = [], 0
                cur.append(s)
                cur_n += sn
            if cur:
                buf, buf_sections, buf_words = [" ".join(cur)], [section], cur_n
                flush()
            continue

        if buf and buf_words + n > MAX_WORDS:
            flush()
        buf.append(text)
        buf_sections.append(section)
        buf_words += n

        # Once past the floor, close the chunk at this clean section boundary
        # rather than dragging an unrelated next section in with it.
        if buf_words >= MIN_WORDS:
            flush()

    flush()
    return chunks


def main() -> int:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    per_file: list[tuple[str, int, int]] = []

    if not SOURCE_ROOT.exists():
        print(f"[corpus] missing source root: {SOURCE_ROOT}", file=sys.stderr)
        return 1

    files = sorted(
        p
        for p in SOURCE_ROOT.rglob("*")
        if p.is_file()
        and p.suffix.lower() in SUFFIXES
        and not p.name.startswith("~$")
        and not p.name.startswith(".")
        and (INCLUDE_QUESTIONNAIRE or QUESTIONNAIRE_DIR not in p.parts)
    )

    skipped = sorted(
        p.name
        for p in SOURCE_ROOT.rglob("*")
        if p.is_file() and not p.name.startswith(".") and p not in files
    )

    if not files:
        print("[corpus] no source documents found", file=sys.stderr)
        return 1

    for path in files:
        reader = {
            ".docx": read_docx_blocks,
            ".xlsx": read_xlsx_blocks,
            ".pdf": read_pdf_blocks,
            ".png": read_image_blocks,
        }[path.suffix.lower()]
        try:
            blocks = reader(path)
        except Exception as e:  # noqa: BLE001 - one bad file must not sink the corpus
            print(f"[corpus] FAILED to read {path.name}: {e}", file=sys.stderr)
            continue

        chunks = pack(blocks)
        for section, text in chunks:
            records.append({"source": path.name, "section": section, "text": text})
        per_file.append((path.name, len(chunks), sum(words(t) for _, t in chunks)))

    with OUT_PATH.open("w") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"Wrote {OUT_PATH.relative_to(REPO_ROOT)}  ({len(records)} chunks from {len(per_file)} files)")
    for name, n, w in per_file:
        print(f"  {n:>4} chunks  {w:>6} words  {name}")
    if skipped:
        print(f"  not indexed ({len(skipped)}): {', '.join(skipped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
