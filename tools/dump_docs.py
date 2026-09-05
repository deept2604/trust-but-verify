import sys, pathlib, warnings, re
warnings.filterwarnings("ignore")
import docx, openpyxl
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
for p in sorted((ROOT/"Files By Regodit").rglob("*")):
    if p.suffix.lower() not in (".docx",".xlsx") or p.name.startswith("~$"): continue
    lines=[]
    if p.suffix.lower()==".docx":
        d=docx.Document(p)
        for para in d.paragraphs:
            t=" ".join(para.text.split())
            if t: lines.append(f"[{para.style.name}] {t}")
        for ti,tb in enumerate(d.tables):
            lines.append(f"[TABLE {ti}]")
            for row in tb.rows:
                cells=[" ".join(c.text.split()) for c in row.cells]
                if any(cells): lines.append(" | ".join(cells))
    else:
        wb=openpyxl.load_workbook(p, data_only=True)
        for ws in wb:
            lines.append(f"[SHEET {ws.title}]")
            for row in ws.iter_rows(values_only=True):
                cells=[str(c).strip() for c in row if c is not None and str(c).strip()]
                if cells: lines.append(" | ".join(cells))
    (OUT/(p.name+".txt")).write_text("\n".join(lines))
    print(f"{len(lines):5d} lines  {p.name}")
