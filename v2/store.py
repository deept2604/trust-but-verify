"""The claim store: SQLite, one row per extracted claim.

v1 was question-shaped - for each of 66 questions, retrieve, ground, answer -
and conflict detection was bolted on with hand-written regex per "axis"
(geo_redundancy, password_rotation). That found 5 real conflicts with no false
positives, but every new kind of contradiction needed new regex.

v2 is claim-shaped. One pass over the corpus turns prose into typed claims:

    subject    what the claim is about      "production environment"
    predicate  which property               "geo_redundancy"
    value      the normalised answer        "single_region"
    quote      the sentence it came from    verbatim, checked
    source     which file                   + section anchor

Everything else is a query over this table:

    answering a question  -> claims matching a predicate
    a CONTRADICTION       -> same subject+predicate, different value,
                             different source. No regex. Falls out for free.
    evidence              -> the quote already on the claim
    corroboration         -> how many independent sources assert the same value

The questionnaire stops being the architecture and becomes one view over this.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterable, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "state" / "claims.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS claims (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    subject      TEXT NOT NULL,
    predicate    TEXT NOT NULL,
    value        TEXT NOT NULL,
    polarity     TEXT NOT NULL DEFAULT 'affirmative',
    quote        TEXT NOT NULL,
    source       TEXT NOT NULL,
    section      TEXT NOT NULL DEFAULT '',
    doc_type     TEXT NOT NULL DEFAULT 'policy',
    asserted_on  TEXT,
    confidence   REAL NOT NULL DEFAULT 0.5,
    extractor    TEXT NOT NULL DEFAULT 'deterministic',
    aspirational INTEGER NOT NULL DEFAULT 0,
    UNIQUE(predicate, value, source, quote) ON CONFLICT IGNORE
);
CREATE INDEX IF NOT EXISTS idx_pred    ON claims(predicate);
CREATE INDEX IF NOT EXISTS idx_subject ON claims(subject);
CREATE INDEX IF NOT EXISTS idx_source  ON claims(source);

-- Answers the user or the agent has settled, keyed by questionnaire id.
CREATE TABLE IF NOT EXISTS answers (
    question_id  TEXT PRIMARY KEY,
    value        TEXT,
    status       TEXT NOT NULL,
    answered_by  TEXT,
    confidence   REAL,
    rationale    TEXT,
    claim_ids    TEXT NOT NULL DEFAULT '[]',
    updated_at   TEXT
);

-- Every prior version of an answer, so a correction never destroys the record.
CREATE TABLE IF NOT EXISTS answer_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id  TEXT NOT NULL,
    value        TEXT,
    status       TEXT,
    answered_by  TEXT,
    replaced_at  TEXT
);
"""


@dataclass
class Claim:
    subject: str
    predicate: str
    value: str
    quote: str
    source: str
    section: str = ""
    doc_type: str = "policy"
    polarity: str = "affirmative"
    asserted_on: Optional[str] = None
    confidence: float = 0.5
    extractor: str = "deterministic"
    # True when the sentence proposes or plans a control rather than asserting
    # one ("Implement a multi-region strategy"). Kept in the store because it is
    # useful signal, but never allowed to contradict a statement of fact.
    aspirational: int = 0
    id: Optional[int] = None

    def as_dict(self) -> dict:
        return asdict(self)


class ClaimStore:
    def __init__(self, path: Path = DB_PATH):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        # The web server answers on a threadpool, so the connection is shared
        # across threads. check_same_thread=False allows that; the lock is what
        # actually makes it safe, and WAL keeps readers from blocking writers.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            self.db.commit()

    # ---- writing --------------------------------------------------------
    def add_many(self, claims: Iterable[Claim]) -> int:
        rows = [
            (c.subject, c.predicate, c.value, c.polarity, c.quote, c.source,
             c.section, c.doc_type, c.asserted_on, c.confidence, c.extractor,
             int(c.aspirational))
            for c in claims
        ]
        with self._lock:
            before = self.count()
            self.db.executemany(
            "INSERT INTO claims (subject,predicate,value,polarity,quote,source,"
            "section,doc_type,asserted_on,confidence,extractor,aspirational) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            self.db.commit()
            return self.count() - before

    def clear_claims(self) -> None:
        with self._lock:
            self.db.execute("DELETE FROM claims")
            self.db.commit()

    # ---- reading --------------------------------------------------------
    def count(self) -> int:
        with self._lock:
            return self.db.execute("SELECT COUNT(*) c FROM claims").fetchone()["c"]

    def _rows_to_claims(self, rows) -> list[Claim]:
        return [Claim(**{k: r[k] for k in r.keys()}) for r in rows]

    def by_predicate(self, predicate: str) -> list[Claim]:
        with self._lock:
            return self._rows_to_claims(
                self.db.execute("SELECT * FROM claims WHERE predicate=? "
                                "ORDER BY confidence DESC", (predicate,)).fetchall())

    def predicates(self) -> list[str]:
        with self._lock:
            return [r["predicate"] for r in
                    self.db.execute("SELECT DISTINCT predicate FROM claims ORDER BY predicate")]

    def all_claims(self) -> list[Claim]:
        with self._lock:
            return self._rows_to_claims(self.db.execute("SELECT * FROM claims").fetchall())

    def contradictions(self, compatible: dict[str, list[list[str]]] | None = None) -> list[dict]:
        """The whole point: same subject+predicate, different value, different source.

        This is a GROUP BY, not a rules engine. Any predicate any extractor
        invents gets contradiction detection for free, which is what v1's
        per-axis regex could never do.
        """
        sql = """
        SELECT subject, predicate,
               COUNT(DISTINCT value)  AS n_values,
               COUNT(DISTINCT source) AS n_sources
        FROM claims
        WHERE aspirational = 0
          -- A predicate that shows up against many different subjects is a
          -- generic slot ("frequency", "scope", "existence"), not a property.
          -- An open-vocabulary extractor invents plenty of those, and letting
          -- them group produces conflicts like "frequency: annual vs quarterly"
          -- between two unrelated things. Conflict axes must name ONE property.
          AND predicate IN (
              SELECT predicate FROM claims
              GROUP BY predicate HAVING COUNT(DISTINCT subject) <= 3
          )
        GROUP BY subject, predicate
        HAVING n_values > 1 AND n_sources > 1
        ORDER BY n_values DESC, predicate
        """
        out = []
        with self._lock:
            rows = self.db.execute(sql).fetchall()
        for row in rows:
            with self._lock:
                claims = self._rows_to_claims(self.db.execute(
                "SELECT * FROM claims WHERE subject=? AND predicate=? AND aspirational=0 "
                    "ORDER BY confidence DESC", (row["subject"], row["predicate"])).fetchall())
            # Only a real disagreement if the differing values come from
            # different documents - one file listing options is not a conflict.
            by_value: dict[str, set] = {}
            for c in claims:
                by_value.setdefault(c.value, set()).add(c.source)

            # Collapse values the predicate declares as the same state at
            # different resolutions, so "aes_256" and "yes" stop looking like
            # a disagreement.
            for group in (compatible or {}).get(row["predicate"], []):
                present = [v for v in group if v in by_value]
                if len(present) > 1:
                    keep = present[0]
                    for other in present[1:]:
                        by_value[keep] |= by_value.pop(other)

            if len(by_value) < 2:
                continue
            # The differing values must come from different documents. One file
            # listing options is not two sources disagreeing.
            if len({s for srcs in by_value.values() for s in srcs}) < 2:
                continue
            if all(by_value[a] == by_value[b] for a in by_value for b in by_value):
                pass
            claims = [c for c in claims if c.value in by_value]
            out.append({"subject": row["subject"], "predicate": row["predicate"],
                        "values": sorted(by_value), "claims": claims})
        return out

    # ---- answers --------------------------------------------------------
    def set_answer(self, question_id: str, value, status: str, *, answered_by=None,
                   confidence=None, rationale="", claim_ids=None, now: str = "") -> None:
        lock = self._lock
        lock.acquire()
        prior = self.db.execute("SELECT * FROM answers WHERE question_id=?",
                                (question_id,)).fetchone()
        if prior:
            self.db.execute(
                "INSERT INTO answer_history (question_id,value,status,answered_by,replaced_at)"
                " VALUES (?,?,?,?,?)",
                (question_id, prior["value"], prior["status"], prior["answered_by"], now))
        self.db.execute(
            "INSERT INTO answers (question_id,value,status,answered_by,confidence,rationale,claim_ids,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)"
            " ON CONFLICT(question_id) DO UPDATE SET value=excluded.value,status=excluded.status,"
            " answered_by=excluded.answered_by,confidence=excluded.confidence,"
            " rationale=excluded.rationale,claim_ids=excluded.claim_ids,updated_at=excluded.updated_at",
            (question_id, value, status, answered_by, confidence, rationale,
             json.dumps(claim_ids or []), now))
        self.db.commit()
        lock.release()

    def get_answer(self, question_id: str) -> Optional[dict]:
        with self._lock:
            r = self.db.execute("SELECT * FROM answers WHERE question_id=?", (question_id,)).fetchone()
        return dict(r) if r else None

    def all_answers(self) -> dict[str, dict]:
        with self._lock:
            return {r["question_id"]: dict(r) for r in self.db.execute("SELECT * FROM answers")}

    def history(self, question_id: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute(
            "SELECT * FROM answer_history WHERE question_id=? ORDER BY id", (question_id,))]
