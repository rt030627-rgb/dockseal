"""Immutable run generations and atomic active-generation promotion."""

from __future__ import annotations

import os
import re
import sqlite3
import uuid
from pathlib import Path

GENERATION_ROOT_NAME = ".dockseal_generations"
ACTIVE_GENERATION_NAME = ".dockseal_active"
_GENERATION_NAME = re.compile(r"gen-[0-9a-f]{32}\Z")
_POINTER_TEMP_NAME = re.compile(r"\.dockseal_active\.[0-9a-f]{32}\.tmp\Z")
_REQUIRED_GENERATION_PATHS = (
    "run_manifest.json",
    "run_manifest.sha256",
    "ligand_result.jsonl",
    "errors.jsonl",
    "benchmark_report.json",
    "stage6_execution.json",
    "results.sqlite",
    "poses",
)


class GenerationError(ValueError):
    """An active-generation pointer or generation directory is invalid."""


def resolve_generation_dir(run_dir: Path) -> Path:
    """Resolve a run root to one immutable generation, or keep a legacy path."""
    root = run_dir.resolve()
    active = root / ACTIVE_GENERATION_NAME
    if not active.exists() and not active.is_symlink():
        return root
    if not active.is_symlink():
        raise GenerationError(f"{ACTIVE_GENERATION_NAME} must be a symlink to a generation directory")
    try:
        generation = active.resolve(strict=True)
        generation_root = (root / GENERATION_ROOT_NAME).resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise GenerationError(f"Cannot resolve active generation pointer: {error}") from error
    if generation.parent != generation_root or not _GENERATION_NAME.fullmatch(generation.name):
        raise GenerationError("Active generation pointer must target a direct gen-<32 hex> child")
    if not generation.is_dir():
        raise GenerationError("Active generation target is not a directory")
    return generation


def create_generation_directory(output: Path) -> Path:
    """Create a unique, inactive generation directory with its poses subdirectory."""
    output.mkdir(parents=True, exist_ok=True)
    generation_root = output / GENERATION_ROOT_NAME
    generation_root.mkdir(parents=True, exist_ok=True)
    generation = generation_root / f"gen-{uuid.uuid4().hex}"
    generation.mkdir()
    (generation / "poses").mkdir()
    return generation


def copy_sqlite_database(source: Path, destination: Path) -> bool:
    """Copy a committed SQLite database through SQLite's backup API."""
    if not source.is_file():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_connection = sqlite3.connect(source)
    destination_connection = sqlite3.connect(destination)
    try:
        source_connection.backup(destination_connection)
        destination_connection.commit()
    finally:
        destination_connection.close()
        source_connection.close()
    return True


def _fsync_file(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _fsync_generation(generation: Path) -> None:
    for path in sorted(generation.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        if path.is_symlink():
            raise GenerationError(f"Generation may not contain symlinks: {path.name}")
        if path.is_file():
            _fsync_file(path)
        elif path.is_dir():
            _fsync_directory(path)
    _fsync_directory(generation)


def cleanup_stale_pointer_temps(output: Path) -> None:
    """Remove only abandoned temporary links created by an interrupted promotion."""
    if not output.is_dir():
        return
    changed = False
    for candidate in output.iterdir():
        if not _POINTER_TEMP_NAME.fullmatch(candidate.name):
            continue
        if not candidate.is_symlink():
            raise GenerationError(f"Pointer temporary path is not a symlink: {candidate.name}")
        target = os.readlink(candidate)
        if not re.fullmatch(r"\.dockseal_generations/gen-[0-9a-f]{32}", target):
            raise GenerationError(f"Pointer temporary link has an invalid target: {candidate.name}")
        candidate.unlink()
        changed = True
    if changed:
        _fsync_directory(output)


def publish_generation(output: Path, generation: Path) -> None:
    """Durably promote one complete generation by swapping a single symlink."""
    output = output.resolve()
    generation = generation.resolve(strict=True)
    generation_root = (output / GENERATION_ROOT_NAME).resolve(strict=True)
    if generation.parent != generation_root or not _GENERATION_NAME.fullmatch(generation.name):
        raise GenerationError("Only a direct gen-<32 hex> child can become active")
    missing = [name for name in _REQUIRED_GENERATION_PATHS if not (generation / name).exists()]
    if missing:
        raise GenerationError(f"Generation is incomplete; missing: {', '.join(missing)}")
    if not (generation / "poses").is_dir():
        raise GenerationError("Generation poses path must be a directory")

    _fsync_generation(generation)
    _fsync_directory(generation_root)
    temporary = output / f".{ACTIVE_GENERATION_NAME}.{uuid.uuid4().hex}.tmp"
    active = output / ACTIVE_GENERATION_NAME
    target = os.path.relpath(generation, output)
    try:
        os.symlink(target, temporary)
        _fsync_directory(output)
        os.replace(temporary, active)
        _fsync_directory(output)
    except OSError as error:
        temporary.unlink(missing_ok=True)
        raise GenerationError(f"Could not atomically promote generation: {error}") from error
