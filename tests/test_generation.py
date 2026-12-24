from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from dockseal.generation import (
    GenerationError,
    cleanup_stale_pointer_temps,
    copy_sqlite_database,
    create_generation_directory,
    publish_generation,
    resolve_generation_dir,
)


def complete_generation(root: Path, label: str) -> Path:
    generation = create_generation_directory(root)
    payloads = {
        "run_manifest.json": f"manifest-{label}\n",
        "run_manifest.sha256": hashlib.sha256(f"manifest-{label}\n".encode()).hexdigest() + "\n",
        "ligand_result.jsonl": f"results-{label}\n",
        "errors.jsonl": f"errors-{label}\n",
        "benchmark_report.json": f"report-{label}\n",
        "stage6_execution.json": f"execution-{label}\n",
        "results.sqlite": f"database-{label}\n",
    }
    for name, content in payloads.items():
        (generation / name).write_text(content, encoding="utf-8")
    (generation / "poses" / "ligand_00001.sdf").write_text(f"pose-{label}\n", encoding="utf-8")
    return generation


def test_active_pointer_switches_all_generation_artifacts_as_one_unit(tmp_path: Path) -> None:
    first = complete_generation(tmp_path, "first")
    publish_generation(tmp_path, first)
    assert resolve_generation_dir(tmp_path) == first.resolve()
    assert (resolve_generation_dir(tmp_path) / "ligand_result.jsonl").read_text(encoding="utf-8") == "results-first\n"

    second = complete_generation(tmp_path, "second")
    publish_generation(tmp_path, second)

    assert resolve_generation_dir(tmp_path) == second.resolve()
    active = resolve_generation_dir(tmp_path)
    for name, prefix in (
        ("run_manifest.json", "manifest-second"),
        ("ligand_result.jsonl", "results-second"),
        ("errors.jsonl", "errors-second"),
        ("benchmark_report.json", "report-second"),
        ("stage6_execution.json", "execution-second"),
        ("results.sqlite", "database-second"),
    ):
        assert (active / name).read_text(encoding="utf-8").startswith(prefix)
    assert (active / "poses" / "ligand_00001.sdf").read_text(encoding="utf-8") == "pose-second\n"


def test_incomplete_generation_cannot_replace_current_active_pointer(tmp_path: Path) -> None:
    first = complete_generation(tmp_path, "first")
    publish_generation(tmp_path, first)
    active_before = resolve_generation_dir(tmp_path)
    incomplete = create_generation_directory(tmp_path)

    with pytest.raises(GenerationError, match="incomplete"):
        publish_generation(tmp_path, incomplete)

    assert resolve_generation_dir(tmp_path) == active_before


def test_resolver_rejects_active_pointer_outside_generation_root(tmp_path: Path) -> None:
    root = tmp_path / "run"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / ".dockseal_generations").mkdir()
    (root / ".dockseal_active").symlink_to(outside, target_is_directory=True)

    with pytest.raises(GenerationError, match="direct gen-"):
        resolve_generation_dir(root)


def test_resume_cleanup_removes_only_stale_generation_pointer_temp(tmp_path: Path) -> None:
    output = tmp_path / "run"
    output.mkdir()
    (output / ".dockseal_generations").mkdir()
    temporary = output / ".dockseal_active.0123456789abcdef0123456789abcdef.tmp"
    temporary.symlink_to(".dockseal_generations/gen-0123456789abcdef0123456789abcdef")

    cleanup_stale_pointer_temps(output)

    assert not temporary.exists()
    assert not temporary.is_symlink()


def test_sqlite_database_copy_uses_backup_api_and_handles_missing_source(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite"
    destination = tmp_path / "copy.sqlite"
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE values_table (value TEXT NOT NULL)")
        connection.execute("INSERT INTO values_table VALUES ('preserved')")

    assert copy_sqlite_database(source, destination) is True
    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT value FROM values_table").fetchone() == ("preserved",)

    assert copy_sqlite_database(tmp_path / "missing.sqlite", tmp_path / "empty.sqlite") is False
    assert not (tmp_path / "empty.sqlite").exists()
