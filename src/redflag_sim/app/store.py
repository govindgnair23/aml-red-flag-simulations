"""App storage: where things live, and the SQLite workflow database.

Card *content* stays in ``<home>/workspace/cards/<id>/card.yaml`` (plus examples and
detector). Card *state* (where it is in the approval flow), jobs, answers, Stage A
summaries, Stage B runs, customer segment templates (``segments``, one row per frozen
version), their detector checks (``segment_checks``, one row per check key) and the audit
trail live in ``<home>/app.sqlite``. ``home`` defaults to the platform data directory
(``~/Library/Application Support/redflag-sim`` on macOS), which the OS sandbox denies to
model-written code.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HOME_ENV = "REDFLAG_SIM_APP_HOME"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    version INTEGER NOT NULL,
    triage TEXT,
    reason TEXT,
    tags TEXT,
    stage_a_version INTEGER,
    detector_sha256 TEXT,
    approved_version INTEGER,
    approved_sha256 TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document TEXT NOT NULL,
    kind TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS intake_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL,
    statement TEXT NOT NULL,
    citation TEXT NOT NULL,
    triage TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL,
    card_id TEXT,
    override TEXT,
    tags TEXT,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    card_id TEXT,
    payload TEXT NOT NULL,
    state TEXT NOT NULL,
    progress TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    pid INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    model TEXT,
    created TEXT NOT NULL,
    started TEXT,
    finished TEXT
);
CREATE TABLE IF NOT EXISTS stage_a (
    card_id TEXT NOT NULL,
    card_version INTEGER NOT NULL,
    passed INTEGER NOT NULL,
    summary TEXT NOT NULL,
    created TEXT NOT NULL,
    PRIMARY KEY (card_id, card_version)
);
CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id TEXT NOT NULL,
    card_version INTEGER NOT NULL,
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    answer TEXT NOT NULL,
    record TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id TEXT NOT NULL,
    event TEXT NOT NULL,
    card_version INTEGER NOT NULL,
    record TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    spec TEXT NOT NULL,
    run_dir TEXT NOT NULL,
    job_id INTEGER,
    status TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '{}',
    created TEXT NOT NULL,
    finished TEXT,
    left_out TEXT,
    gate TEXT
);
CREATE TABLE IF NOT EXISTS segments (
    segment_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    name TEXT NOT NULL,
    template TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    state TEXT NOT NULL,
    created TEXT NOT NULL,
    approved_by TEXT,
    approved_at TEXT,
    about_revision INTEGER,
    PRIMARY KEY (segment_id, version)
);
CREATE TABLE IF NOT EXISTS segment_checks (
    check_key TEXT PRIMARY KEY,
    flag_id TEXT,
    segment_id TEXT,
    segment_version INTEGER,
    result TEXT NOT NULL,
    detail TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class AppPaths:
    home: Path

    @classmethod
    def default(cls) -> AppPaths:
        raw = os.environ.get(HOME_ENV)
        if raw:
            return cls(Path(raw).expanduser())
        from platformdirs import user_data_path

        return cls(user_data_path("redflag-sim", appauthor=False))

    @property
    def db(self) -> Path:
        return self.home / "app.sqlite"

    @property
    def cards(self) -> Path:
        return self.home / "workspace" / "cards"

    @property
    def institution(self) -> Path:
        """The saved institution profile (absent until it is first saved)."""
        return self.home / "workspace" / "institution.yaml"

    @property
    def runs(self) -> Path:
        return self.home / "runs"

    @property
    def uploads(self) -> Path:
        return self.home / "uploads"

    def card_dir(self, card_id: str) -> Path:
        return self.cards / card_id

    def ensure(self) -> None:
        for d in (self.home, self.cards, self.runs, self.uploads):
            d.mkdir(parents=True, exist_ok=True)
        self.home.chmod(0o700)


#: Columns added after the first release, as (table, column); added to older homes on open.
ADDED_COLUMNS = (("cards", "tags"), ("intake_items", "tags"), ("runs", "left_out"), ("runs", "gate"))


class Store:
    """Thin SQLite access. One connection per operation, so UI threads and the worker can share it."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(SCHEMA)
            for table, column in ADDED_COLUMNS:  # homes created before the column existed
                have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
                if column not in have:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        with self.connect() as con:
            row = con.execute(sql, args).fetchone()
        return dict(row) if row is not None else None

    def all(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        with self.connect() as con:
            return [dict(r) for r in con.execute(sql, args).fetchall()]

    def run(self, sql: str, *args: Any) -> int:
        with self.connect() as con:
            cursor = con.execute(sql, args)
            return int(cursor.lastrowid or 0)

    # ------------------------------------------------------------------ settings
    def setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key = ?", key)
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self.run("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 key, json.dumps(value))
