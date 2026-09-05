"""Extract the real 66 questions + topics from the Regodit questionnaire xlsx."""
import json, sys, warnings, pathlib
warnings.filterwarnings("ignore")
import openpyxl

ROOT = pathlib.Path(__file__).resolve().parent.parent
XLSX = ROOT / "Files By Regodit/1. Sample_Vendor questionnaire/Regodit_Comprehensive_Vendor_Security_Questionnaire_Clean.xlsx"

def extract():
    ws = openpyxl.load_workbook(XLSX).active
    ws = openpyxl.load_workbook(XLSX)["Vendor Security Responses"]
    out, topic = [], None
    for a, b in ws.iter_rows(min_row=1, max_col=2, values_only=True):
        if a is None or b is None:
            continue
        a, b = str(a).strip(), str(b).strip()
        if a.lower() == "topic":
            topic = b
            continue
        try:
            qid = str(int(float(a)))
        except ValueError:
            continue
        out.append({"question_id": qid, "topic": topic, "question": " ".join(b.split())})
    return out

if __name__ == "__main__":
    qs = extract()
    print(f"extracted {len(qs)} questions across {len(set(q['topic'] for q in qs))} topics")
    for t in dict.fromkeys(q["topic"] for q in qs):
        ids = [q["question_id"] for q in qs if q["topic"] == t]
        print(f"  {t:38s} {ids[0]}-{ids[-1]} ({len(ids)})")
    (ROOT / "tools/_questions.json").write_text(json.dumps(qs, indent=2))
