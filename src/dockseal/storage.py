"""SQLite WAL storage with a single-writer interface."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Self

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    created_at_utc TEXT NOT NULL,
    manifest_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ligands (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    ligand_id TEXT NOT NULL,
    record_status TEXT NOT NULL,
    failure_reason TEXT,
    result_json TEXT NOT NULL,
    PRIMARY KEY (run_id, ligand_id)
);
CREATE TABLE IF NOT EXISTS errors (
    error_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    ligand_id TEXT,
    failure_reason TEXT NOT NULL,
    error_json TEXT NOT NULL
);
"""


class SQLiteWriter:
    """Own one SQLite connection for serialized writes to a run database."""

    def __init__(self, path: Path):
        self.path = path
        self.connection: sqlite3.Connection | None = None

    def __enter__(self) -> Self:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript(SCHEMA)
        return self

    def add_run(self, run_id: str, created_at_utc: str, manifest: dict[str, Any]) -> None:
        self._connection().execute(
            "INSERT INTO runs(run_id, created_at_utc, manifest_json) VALUES (?, ?, ?)",
            (run_id, created_at_utc, json.dumps(manifest, sort_keys=True)),
        )

    def add_ligand(
        self,
        run_id: str,
        ligand_id: str,
        record_status: str,
        result: dict[str, Any],
        failure_reason: str | None = None,
    ) -> None:
        self._connection().execute(
            "INSERT INTO ligands(run_id, ligand_id, record_status, failure_reason, result_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (run_id, ligand_id, record_status, failure_reason, json.dumps(result, sort_keys=True)),
        )

    def add_error(
        self,
        run_id: str,
        failure_reason: str,
        error: dict[str, Any],
        ligand_id: str | None = None,
    ) -> None:
        self._connection().execute(
            "INSERT INTO errors(run_id, ligand_id, failure_reason, error_json) VALUES (?, ?, ?, ?)",
            (run_id, ligand_id, failure_reason, json.dumps(error, sort_keys=True)),
        )

    def _connection(self) -> sqlite3.Connection:
        if self.connection is None:
            raise RuntimeError("SQLiteWriter must be entered before use")
        return self.connection

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        connection = self._connection()
        if exc_type is None:
            connection.commit()
        else:
            connection.rollback()
        connection.close()
        self.connection = None
