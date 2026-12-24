"""Append-only JSONL error recording and run conservation checks."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dockseal.exit_codes import ProcessExitCode


class ConservationError(ValueError):
    """Raised when run input, preparation, and docking counts do not balance."""


def append_error(
    path: Path,
    *,
    run_id: str,
    ligand_id: str | None,
    failure_reason: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> None:
    record = {
        "created_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "run_id": run_id,
        "ligand_id": ligand_id,
        "failure_reason": failure_reason,
        "message": message,
        "details": details or {},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        handle.flush()


def assert_conservation(
    input_n: int,
    prep_ok: int,
    prep_fail: int,
    dock_ok: int,
    dock_fail: int,
) -> None:
    counts = (input_n, prep_ok, prep_fail, dock_ok, dock_fail)
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counts):
        raise ConservationError("All conservation counts must be non-negative integers")
    if input_n != prep_ok + prep_fail:
        raise ConservationError(
            f"Preparation counts do not balance: input={input_n}, prepared={prep_ok}, failed={prep_fail}"
        )
    if prep_ok != dock_ok + dock_fail:
        raise ConservationError(
            f"Docking counts do not balance: prepared={prep_ok}, docked={dock_ok}, failed={dock_fail}"
        )


def process_exit_code(input_n: int, dock_ok: int) -> ProcessExitCode:
    counts = (input_n, dock_ok)
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counts):
        raise ConservationError("Run totals must be non-negative integers")
    if input_n > 0 and dock_ok == 0:
        return ProcessExitCode.ALL_LIGANDS_FAILED
    return ProcessExitCode.OK
