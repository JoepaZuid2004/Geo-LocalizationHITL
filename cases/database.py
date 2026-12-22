"""The case database: one SQLite row per case, for listing cases and the map view.

The case's events.jsonl is the source of truth (CLAUDE.md, Audit trail); this table is
an index over it. It also keeps each log's head (number of events and last hash), the
one thing the log cannot check by itself: whether lines were cut off at its end.

Layout on disk (folder from cases/config.py, outside the repo):

    <case_dir>/cases.sqlite
    <case_dir>/<case_id>/events.jsonl

SQLite is a database in a single file, built into Python (module sqlite3): no server.
"""

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from audit.events import EventLog, GENESIS_HASH, read_events
from sdss.claim import Claim

# Case status: the loop is running / the tree reached an outcome / the journalist gave
# the final verdict.
OPEN, OUTCOME, CLOSED = "open", "outcome", "closed"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_id         TEXT PRIMARY KEY,
    created_utc     TEXT NOT NULL,
    updated_utc     TEXT NOT NULL,
    target          TEXT NOT NULL,
    claim_kind      TEXT,
    claim_label     TEXT,
    claim_lat       REAL,
    claim_lon       REAL,
    status          TEXT NOT NULL,
    tool_location   TEXT,
    tool_claim      TEXT,
    tool_reason     TEXT,
    final_location  TEXT,
    final_claim     TEXT,
    override_reason TEXT,
    override_note   TEXT,
    entry_text      TEXT,
    events_path     TEXT NOT NULL,
    event_count     INTEGER NOT NULL,
    last_hash       TEXT NOT NULL
)
"""


# Columns added after the first version of SCHEMA: name -> SQL type.
ADDED_COLUMNS = {"entry_text": "TEXT"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class CaseRow:
    """One row of the table (see SCHEMA for the columns)."""

    case_id: str
    created_utc: str
    updated_utc: str
    target: str
    claim_kind: str | None
    claim_label: str | None
    claim_lat: float | None
    claim_lon: float | None
    status: str
    tool_location: str | None
    tool_claim: str | None
    tool_reason: str | None
    final_location: str | None
    final_claim: str | None
    override_reason: str | None
    override_note: str | None
    entry_text: str | None
    events_path: str
    event_count: int
    last_hash: str


class LogMismatch(Exception):
    """The event log does not match the head stored in the database."""


class CaseDatabase:
    """The table in <case_dir>/cases.sqlite, and the case folders next to it."""

    def __init__(self, case_dir: Path) -> None:
        self.case_dir = Path(case_dir)
        self.case_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.case_dir / "cases.sqlite"
        with self._connect() as db:
            db.execute(SCHEMA)
            # A database made before a column existed gets it added (empty for old cases).
            # Columns are only ever added, never removed or renamed.
            existing = {row["name"] for row in db.execute("PRAGMA table_info(cases)")}
            for name, sql_type in ADDED_COLUMNS.items():
                if name not in existing:
                    db.execute(f"ALTER TABLE cases ADD COLUMN {name} {sql_type}")

    @contextmanager
    def _connect(self):
        """`with self._connect() as db:` commits at the end of the block, or rolls back
        if anything inside fails (a row is never half-updated), and always closes the
        connection (an open one keeps the file locked on Windows)."""
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # --- creating and reading cases --------------------------------------------------

    def new_case_id(self, today: str | None = None) -> str:
        """The next free id for today: "case-20261214-001", "case-20261214-002", ..."""
        day = today or datetime.now(timezone.utc).strftime("%Y%m%d")
        with self._connect() as db:
            taken = db.execute("SELECT COUNT(*) FROM cases WHERE case_id LIKE ?",
                               (f"case-{day}-%",)).fetchone()[0]
        return f"case-{day}-{taken + 1:03d}"

    def create(self, target: str, claim: Claim | None = None,
               case_id: str | None = None) -> str:
        """Add a case row and an empty case folder; return the case id.

        The claim is stored as one point for the map: the centre of a point or place
        claim, a point inside a region or country claim (shapely's representative_point).
        The full claim goes into the event log (enter_claim).
        """
        case_id = case_id or self.new_case_id()
        folder = self.case_dir / case_id
        folder.mkdir()  # fails if it exists: a case folder is never reused
        lat = lon = None
        if claim is not None and claim.source.get("lat") is not None:
            lat, lon = claim.source["lat"], claim.source["lon"]  # point or place: its centre
        elif claim is not None:
            inside = claim.geometry.representative_point()  # always inside the shape
            lat, lon = inside.y, inside.x
        now = utc_now()
        with self._connect() as db:
            db.execute(
                "INSERT INTO cases (case_id, created_utc, updated_utc, target, claim_kind,"
                " claim_label, claim_lat, claim_lon, status, events_path, event_count,"
                " last_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (case_id, now, now, target, claim.kind if claim else None,
                 claim.label if claim else None, lat, lon, OPEN,
                 f"{case_id}/events.jsonl", 0, GENESIS_HASH))
        return case_id

    def get(self, case_id: str) -> CaseRow:
        with self._connect() as db:
            row = db.execute("SELECT * FROM cases WHERE case_id = ?", (case_id,)).fetchone()
        if row is None:
            raise KeyError(case_id)
        return CaseRow(**dict(row))

    def list_cases(self) -> list[CaseRow]:
        """All cases, newest first (for the map view and the case list)."""
        with self._connect() as db:
            rows = db.execute("SELECT * FROM cases ORDER BY created_utc DESC, case_id DESC")
            return [CaseRow(**dict(row)) for row in rows]

    # --- the event log ---------------------------------------------------------------

    def open_log(self, case_id: str) -> EventLog:
        """The case's event log, after checking it against the stored head.

        - The log's chain must be intact (EventLog checks that).
        - The stored head must still be in the log: event number event_count has hash
          last_hash. Otherwise lines were removed or changed at the end -> LogMismatch.
        - The log may be ahead of the database (the program stopped between writing an
          event and updating this row); then the row is brought up to date, because the
          log is the source of truth.
        """
        row = self.get(case_id)
        path = self.case_dir / row.events_path
        log = EventLog(path)
        if row.event_count > 0:
            events = read_events(path)
            if len(events) < row.event_count or \
                    events[row.event_count - 1]["hash"] != row.last_hash:
                raise LogMismatch(f"{case_id}: the database expects event {row.event_count} "
                                  f"with hash {row.last_hash[:12]}..., the log does not have it")
        if log.head() != (row.event_count, row.last_hash):
            self.save_head(case_id, log)
        return log

    def save_head(self, case_id: str, log: EventLog) -> None:
        """Store the log's current head; call after every append."""
        count, last_hash = log.head()
        self._update(case_id, event_count=count, last_hash=last_hash)

    # --- outcome and verdict ---------------------------------------------------------

    def save_outcome(self, case_id: str, tree: dict) -> None:
        """Store the latest decision-tree result (the "tree" part of an outcome record).

        Status becomes OUTCOME when the tree says finished, else stays OPEN. A closed case
        is not changed any more.
        """
        if self.get(case_id).status == CLOSED:
            raise ValueError(f"{case_id} is closed")
        self._update(case_id, tool_location=tree["location"],
                     tool_claim=tree["claim_verdict"], tool_reason=tree["reason"],
                     status=OUTCOME if tree["finished"] else OPEN)

    def close(self, case_id: str, final_location: str, final_claim: str | None,
              override_reason: str | None = None, override_note: str | None = None,
              entry_text: str | None = None) -> None:
        """The journalist's final verdict, stored apart from the tool's outcome.

        It has the same two parts (location conclusion, claim verdict). If either part
        differs from the tool's, an override reason is required (CLAUDE.md, step 5).
        entry_text: the database entry made from the verdict (cases/report.py).
        """
        row = self.get(case_id)
        if row.status == CLOSED:
            raise ValueError(f"{case_id} is closed already")
        if row.claim_kind is None and final_claim is not None:
            raise ValueError("a case without a claim has no claim verdict")
        differs = (final_location, final_claim) != (row.tool_location, row.tool_claim)
        if differs and not override_reason:
            raise ValueError(f"the verdict ({final_location}, {final_claim}) differs from "
                             f"the tool's ({row.tool_location}, {row.tool_claim}): "
                             "give an override reason")
        self._update(case_id, final_location=final_location, final_claim=final_claim,
                     override_reason=override_reason if differs else None,
                     override_note=override_note, entry_text=entry_text, status=CLOSED)

    def _update(self, case_id: str, **columns) -> None:
        # Column names come from this module only, never from user input.
        assignments = ", ".join(f"{name} = ?" for name in columns)
        with self._connect() as db:
            changed = db.execute(f"UPDATE cases SET {assignments}, updated_utc = ? "
                                 "WHERE case_id = ?",
                                 (*columns.values(), utc_now(), case_id)).rowcount
        if changed == 0:
            raise KeyError(case_id)
