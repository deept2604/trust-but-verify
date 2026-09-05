"""Corpus loading: Track A's real files if present, local stub otherwise.

Contract (docs/profile_schema.md):
  state/chunks.jsonl        {"source","section","text"}   per line
  seed/question_cards.json  [{question_id, topic, question, keywords,
                              acronym_expansions, expected_doc_types,
                              expected_answer_shape}]

Track A (Niked) owns those two paths. Until they land we read the *.stub.*
equivalents built by tools/build_stub_corpus.py. Nothing else in the engine
knows which source won — swapping is a file drop plus a re-run.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REAL_CHUNKS = ROOT / "state" / "chunks.jsonl"
STUB_CHUNKS = ROOT / "state" / "chunks.stub.jsonl"
REAL_CARDS = ROOT / "seed" / "question_cards.json"
STUB_CARDS = ROOT / "seed" / "question_cards.stub.json"

REQUIRED_CHUNK_KEYS = {"source", "section", "text"}

_MOJIBAKE = ("â€™", "â€œ", "â€\x9d", "â€”", "â€“", "â€˜")


def _fix_mojibake(text: str) -> str:
    """Repair UTF-8-read-as-cp1252 damage carried in from the source documents.

    "applicationâ€™s" is in Regodit's own VAPT report. Repairing here (rather than
    in whichever tool built the chunks) keeps chunk text and quoted evidence
    identical no matter who produced chunks.jsonl — the verbatim quote check
    compares against exactly this text, and it is what lands in the questionnaire.
    """
    if not any(m in text for m in _MOJIBAKE):
        return text
    try:
        return text.encode("cp1252", errors="strict").decode("utf-8", errors="strict")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
REQUIRED_CARD_KEYS = {"question_id", "topic", "question", "expected_answer_shape"}


class CorpusError(RuntimeError):
    pass


def _pick(real: Path, stub: Path, label: str) -> tuple[Path, bool]:
    if real.exists() and real.stat().st_size > 0:
        return real, True
    if stub.exists():
        return stub, False
    raise CorpusError(
        f"No {label} available: neither {real.name} (Track A) nor {stub.name} "
        f"(stub) exists. Run tools/build_stub_corpus.py."
    )


def load_chunks() -> tuple[list[dict], bool]:
    """Return (chunks, is_real). Malformed lines are skipped loudly, not fatally."""
    path, is_real = _pick(REAL_CHUNKS, STUB_CHUNKS, "chunk corpus")
    chunks, bad = [], 0
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if not REQUIRED_CHUNK_KEYS <= obj.keys() or not str(obj.get("text", "")).strip():
            bad += 1
            continue
        obj["text"] = _fix_mojibake(obj["text"])
        obj["section"] = _fix_mojibake(str(obj.get("section", "")))
        chunks.append(obj)
    if bad:
        print(f"[corpus] warning: skipped {bad} malformed line(s) in {path.name}")
    if not chunks:
        raise CorpusError(f"{path.name} contained no usable chunks")
    return chunks, is_real


def load_cards() -> tuple[list[dict], bool]:
    path, is_real = _pick(REAL_CARDS, STUB_CARDS, "question cards")
    cards = json.loads(path.read_text())
    missing = [c.get("question_id") for c in cards if not REQUIRED_CARD_KEYS <= c.keys()]
    if missing:
        raise CorpusError(
            f"{path.name}: {len(missing)} card(s) missing required keys "
            f"{sorted(REQUIRED_CARD_KEYS)} (first: {missing[0]!r})"
        )
    return cards, is_real


def describe() -> str:
    _, chunks_real = load_chunks()
    _, cards_real = load_cards()
    tag = lambda real: "REAL (Track A)" if real else "STUB (local fallback)"
    return f"chunks={tag(chunks_real)}  cards={tag(cards_real)}"
