"""Verify completed run artifacts and their conservation counts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from dockseal.logging_io import ConservationError, assert_conservation, process_exit_code
from dockseal.manifest import ManifestValidationError, validate_manifest


class RunVerificationError(ValueError):
    """The run directory does not contain a consistent complete result."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RunVerificationError(f"Cannot read {path.name}: {error}") from error
    if not isinstance(value, dict):
        raise RunVerificationError(f"{path.name} must contain a JSON object")
    return value


def _json_lines(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        result = [json.loads(line) for line in lines if line.strip()]
    except (OSError, json.JSONDecodeError) as error:
        raise RunVerificationError(f"Cannot read {path.name}: {error}") from error
    if any(not isinstance(item, dict) for item in result):
        raise RunVerificationError(f"{path.name} must contain JSON objects")
    return result


def verify_run_artifacts(run_dir: Path) -> dict[str, Any]:
    manifest = _json_object(run_dir / "run_manifest.json")
    try:
        validate_manifest(manifest)
    except ManifestValidationError as error:
        raise RunVerificationError(str(error)) from error
    hashes = manifest.get("artifact_sha256")
    if not isinstance(hashes, dict):
        raise RunVerificationError("Manifest must record artifact_sha256")
    required_artifacts = {"ligand_result.jsonl", "errors.jsonl", "benchmark_report.json"}
    if not required_artifacts.issubset(hashes):
        raise RunVerificationError("Manifest is missing a required artifact hash")
    for name, expected in hashes.items():
        if not isinstance(name, str) or Path(name).name != name or name in (".", ".."):
            raise RunVerificationError("Artifact names must be safe run-directory filenames")
        try:
            actual = sha256_file(run_dir / name)
        except OSError as error:
            raise RunVerificationError(f"Missing artifact {name}: {error}") from error
        if not isinstance(expected, str) or expected != actual:
            raise RunVerificationError(f"Artifact hash mismatch for {name}")
    rows = _json_lines(run_dir / "ligand_result.jsonl")
    _json_lines(run_dir / "errors.jsonl")
    _json_object(run_dir / "benchmark_report.json")
    if "stage6_execution.json" in hashes:
        _json_object(run_dir / "stage6_execution.json")
    counts = manifest.get("counts")
    if not isinstance(counts, dict):
        raise RunVerificationError("Manifest counts must be an object")
    try:
        n = counts["input_ligands"]
        prep_ok = counts["prep_succeeded"]
        prep_fail = counts["prep_failed"]
        dock_ok = counts["dock_succeeded"]
        dock_fail = counts["dock_failed"]
        assert_conservation(n, prep_ok, prep_fail, dock_ok, dock_fail)
        status = process_exit_code(n, dock_ok)
    except (KeyError, ConservationError) as error:
        raise RunVerificationError(f"Invalid run counts: {error}") from error
    if len(rows) != n:
        raise RunVerificationError(f"Expected {n} ligand result records, found {len(rows)}")
    ids = [row.get("ligand_id") for row in rows]
    if any(not isinstance(value, str) or not value for value in ids) or len(set(ids)) != len(ids):
        raise RunVerificationError("Ligand result identifiers must be nonempty and unique")
    if status:
        raise RunVerificationError(f"Run has no successful dockings: exit {int(status)}")
    return manifest
