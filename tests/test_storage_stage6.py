from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from dockseal.storage import SQLiteWriter


def test_sqlite_writer_upserts_resume_rows_and_replaces_errors(tmp_path: Path) -> None:
    path = tmp_path / "results.sqlite"
    manifest: dict[str, Any] = {"stage6_input_signature": "abc123"}
    first_error = {"ligand_id": "L1", "failure_reason": "POSEBUSTERS_FAILED", "message": "flagged"}
    replacement_error = {"ligand_id": "L1", "failure_reason": "POCKET_SANITY_FAILED", "message": "outside"}

    with SQLiteWriter(path) as writer:
        writer.upsert_run("run", "2026-12-24T00:00:00Z", manifest)
        writer.upsert_ligand("run", "L1", "OK_FLAGGED", {"round": 1}, "POSEBUSTERS_FAILED")
        writer.replace_ligand_errors("run", "L1", [first_error])
        writer.commit()
        assert writer.get_run_manifest("run") == manifest
        assert writer.list_run_ids() == ["run"]

    with SQLiteWriter(path) as writer:
        writer.upsert_run("run", "2026-12-24T00:01:00Z", {**manifest, "resumed": True})
        writer.upsert_ligand("run", "L1", "OK", {"round": 2}, None)
        writer.replace_ligand_errors("run", "L1", [replacement_error])
        writer.commit()

    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert connection.execute("SELECT record_status, result_json FROM ligands").fetchone() == (
            "OK",
            '{"round": 2}',
        )
        error_rows = connection.execute(
            "SELECT failure_reason, error_json FROM errors WHERE run_id=? AND ligand_id=?", ("run", "L1")
        ).fetchall()
    assert len(error_rows) == 1
    assert error_rows[0][0] == "POCKET_SANITY_FAILED"
    assert '"message": "outside"' in error_rows[0][1]
