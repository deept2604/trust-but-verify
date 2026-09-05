"""state/profile.json — the frozen cross-track contract (docs/profile_schema.md).

Statuses: verified_from_docs | confirmed_by_user | conflict | unknown
`conflict` is internal/transient and must never reach the exporter; resolve()
converts it to confirmed_by_user and keeps the conflict object as audit trail.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

PROFILE_PATH = Path(__file__).resolve().parent.parent / "state" / "profile.json"

VERIFIED = "verified_from_docs"
CONFIRMED = "confirmed_by_user"
CONFLICT = "conflict"
UNKNOWN = "unknown"
VALID_STATUSES = {VERIFIED, CONFIRMED, CONFLICT, UNKNOWN}

# Keys copied into history when a fact is superseded (history holds prior
# versions of value/status/evidence, oldest first — per the schema doc).
_HISTORY_KEYS = ("value", "status", "evidence", "asked_at")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def empty() -> dict:
    return {"facts": {}, "conflicts": []}


def load() -> dict:
    if not PROFILE_PATH.exists():
        return empty()
    try:
        data = json.loads(PROFILE_PATH.read_text())
    except json.JSONDecodeError as e:
        raise ValueError(f"{PROFILE_PATH} is not valid JSON ({e}); refusing to overwrite it") from e
    data.setdefault("facts", {})
    data.setdefault("conflicts", [])
    return data


def save(profile: dict) -> None:
    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_PATH.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n")


def get_fact(profile: dict, question_id: str) -> Optional[dict]:
    return profile["facts"].get(str(question_id))


def is_answered(profile: dict, question_id: str) -> bool:
    """Requirement 5: never ask the same question twice.

    `unknown` counts as unanswered so a re-run retries it; anything else is done.
    """
    fact = get_fact(profile, question_id)
    return bool(fact) and fact.get("status") in (VERIFIED, CONFIRMED)


def set_fact(profile: dict, card: dict, value: Any, status: str,
             evidence: Optional[list[dict]] = None,
             conflict: Optional[dict] = None,
             asked: bool = False,
             confidence: Optional[float] = None,
             answered_by: Optional[str] = None) -> dict:
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status {status!r}; expected one of {sorted(VALID_STATUSES)}")
    qid = str(card["question_id"])
    existing = profile["facts"].get(qid)

    entry = {
        "topic": card["topic"],
        "question": card["question"],
        "value": value,
        "status": status,
        "evidence": evidence or [],
        "conflict": conflict,
        "history": list(existing.get("history", [])) if existing else [],
        "asked_at": now() if asked else (existing or {}).get("asked_at"),
        # Per the schema: confidence is the grounding pass's own confidence in
        # the quote and is only meaningful for verified_from_docs. A person's
        # answer is not a confidence-scored claim, so it stays null.
        "confidence": round(float(confidence), 3) if (confidence is not None and status == VERIFIED) else None,
        # Who supplied a human answer. Null for doc-derived and unanswered facts.
        "answered_by": answered_by if status in (CONFIRMED, CONFLICT) else None,
    }
    if existing:
        # Correction / re-answer: keep the prior version, oldest first.
        entry["history"].append({k: existing.get(k) for k in _HISTORY_KEYS})
    profile["facts"][qid] = entry
    return entry


def record_conflict(profile: dict, conflict) -> None:
    row = {
        "field": conflict.question_id,
        "description": conflict.description,
        "sources": conflict.sources,
        "resolved": False,
    }
    for existing in profile["conflicts"]:
        if existing["field"] == row["field"] and existing["description"] == row["description"]:
            return
    profile["conflicts"].append(row)


def resolve_conflict(profile: dict, question_id: str, value: Any, resolution: str,
                     answered_by: Optional[str] = None) -> dict:
    """The ONLY exit from status 'conflict'. Lands on confirmed_by_user."""
    qid = str(question_id)
    fact = profile["facts"].get(qid)
    if fact is None:
        raise KeyError(f"cannot resolve unknown question_id {qid!r}")
    fact["history"].append({k: fact.get(k) for k in _HISTORY_KEYS})
    fact["value"] = value
    fact["status"] = CONFIRMED
    fact["asked_at"] = now()
    fact["confidence"] = None          # a resolved answer is a person's, not the model's
    if answered_by:
        fact["answered_by"] = answered_by
    if fact.get("conflict"):
        fact["conflict"]["resolution"] = resolution
        fact["conflict"]["resolved_by"] = "user"
    for row in profile["conflicts"]:
        if row["field"] == qid:
            row["resolved"] = True
    return fact


def summary(profile: dict) -> dict:
    counts = {s: 0 for s in VALID_STATUSES}
    for fact in profile["facts"].values():
        counts[fact.get("status", UNKNOWN)] = counts.get(fact.get("status", UNKNOWN), 0) + 1
    counts["total_answered"] = len(profile["facts"])
    counts["conflicts_open"] = sum(1 for c in profile["conflicts"] if not c["resolved"])
    counts["conflicts_total"] = len(profile["conflicts"])
    return counts
