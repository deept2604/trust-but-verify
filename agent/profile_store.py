"""Persistent security profile — JSON on disk, no DB (hackathon time budget)."""
import json
from pathlib import Path
from typing import Any, Optional

PROFILE_PATH = Path(__file__).resolve().parent.parent / "state" / "profile.json"

VERIFIED = "verified_from_docs"
CONFIRMED = "confirmed_by_user"
UNKNOWN = "unknown_needs_confirmation"


def load() -> dict:
    return json.loads(PROFILE_PATH.read_text())


def save(profile: dict) -> None:
    PROFILE_PATH.write_text(json.dumps(profile, indent=2))


def get_fact(profile: dict, field: str) -> Optional[dict]:
    return profile["facts"].get(field)


def set_fact(
    profile: dict,
    field: str,
    value: Any,
    status: str,
    evidence: Optional[list[dict]] = None,
) -> None:
    existing = profile["facts"].get(field)
    entry = {
        "value": value,
        "status": status,
        "evidence": evidence or [],
    }
    if existing:
        entry["history"] = existing.get("history", []) + [
            {k: v for k, v in existing.items() if k != "history"}
        ]
    profile["facts"][field] = entry


def add_conflict(profile: dict, field: str, description: str, sources: list[str]) -> None:
    profile["conflicts"].append(
        {"field": field, "description": description, "sources": sources, "resolved": False}
    )
