"""Track A (Corpus), output 1 of 2: build state/chunks.jsonl.

Reads every .docx / .xlsx under the source folders below and emits one JSON
object per line, per the corpus contract in docs/profile_schema.md:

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
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import openpyxl
from docx import Document
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIRS = [
    REPO_ROOT / "Files By Regodit" / "2. Company policies",
    REPO_ROOT / "Files By Regodit" / "3. Security Assessment Reports",
    REPO_ROOT / "Files By Regodit" / "5. Infrastructure_internal info",
]
OUT_PATH = REPO_ROOT / "state" / "chunks.jsonl"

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

    files: list[Path] = []
    for directory in SOURCE_DIRS:
        if not directory.exists():
            print(f"[corpus] missing source dir, skipping: {directory}", file=sys.stderr)
            continue
        files += sorted(p for p in directory.iterdir() if p.suffix.lower() in (".docx", ".xlsx") and not p.name.startswith("~$"))

    if not files:
        print("[corpus] no source documents found", file=sys.stderr)
        return 1

    for path in files:
        try:
            blocks = read_docx_blocks(path) if path.suffix.lower() == ".docx" else read_xlsx_blocks(path)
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
