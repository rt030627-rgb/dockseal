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

    def upsert_run(self, run_id: str, created_at_utc: str, manifest: dict[str, Any]) -> None:
        self._connection().execute(
            "INSERT INTO runs(run_id, created_at_utc, manifest_json) VALUES (?, ?, ?) "
            "ON CONFLICT(run_id) DO UPDATE SET "
            "created_at_utc=excluded.created_at_utc, manifest_json=excluded.manifest_json",
            (run_id, created_at_utc, json.dumps(manifest, sort_keys=True)),
        )

    def get_run_manifest(self, run_id: str) -> dict[str, Any] | None:
        row = self._connection().execute(
            "SELECT manifest_json FROM runs WHERE run_id=?", (run_id,)
        ).fetchone()
        if row is None:
            return None
        value = json.loads(row[0])
        if not isinstance(value, dict):
            raise TypeError(f"Stored manifest for run {run_id} must be an object")
        return value

    def list_run_ids(self) -> list[str]:
        rows = self._connection().execute("SELECT run_id FROM runs ORDER BY run_id").fetchall()
        return [str(row[0]) for row in rows]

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

    def upsert_ligand(
        self,
        run_id: str,
        ligand_id: str,
        record_status: str,
        result: dict[str, Any],
        failure_reason: str | None = None,
    ) -> None:
        self._connection().execute(
            "INSERT INTO ligands(run_id, ligand_id, record_status, failure_reason, result_json) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(run_id, ligand_id) DO UPDATE SET "
            "record_status=excluded.record_status, failure_reason=excluded.failure_reason, "
            "result_json=excluded.result_json",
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

    def replace_ligand_errors(
        self,
        run_id: str,
        ligand_id: str,
        errors: list[dict[str, Any]],
    ) -> None:
        connection = self._connection()
        connection.execute("DELETE FROM errors WHERE run_id=? AND ligand_id=?", (run_id, ligand_id))
        for error in errors:
            self.add_error(run_id, str(error["failure_reason"]), error, ligand_id)

    def commit(self) -> None:
        self._connection().commit()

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
