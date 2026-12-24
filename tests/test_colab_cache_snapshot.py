from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from dockseal.cache import CacheKey, ContentAddressedCache
from dockseal.descriptors import DescriptorResult
from dockseal.pipeline import _check_output_directory
from dockseal.posebusters_gate import PoseBustersReport
from dockseal.prep import PreparedLigand


_SCRIPT_SPEC = importlib.util.spec_from_file_location(
    "colab_cache_snapshot", Path(__file__).parents[1] / "scripts" / "colab_cache_snapshot.py"
)
assert _SCRIPT_SPEC is not None and _SCRIPT_SPEC.loader is not None
_SCRIPT = importlib.util.module_from_spec(_SCRIPT_SPEC)
_SCRIPT_SPEC.loader.exec_module(_SCRIPT)
archive_verified_results = _SCRIPT.archive_verified_results
SnapshotError = _SCRIPT.SnapshotError
main = _SCRIPT.main
restore_latest_cache = _SCRIPT.restore_latest_cache
snapshot_cache = _SCRIPT.snapshot_cache


def _worker_task(cache_root: Path) -> dict[str, object]:
    return {
        "index": 1,
        "source": {"ligand_id": "ligand-1", "smiles": "CCO", "active": True},
        "global_seed": 42,
        "cpu": 1,
        "center": (0.0, 0.0, 0.0),
        "size": (20.0, 20.0, 20.0),
        "receptor_pdb": "/tmp/receptor.pdb",
        "receptor_pdbqt": "/tmp/receptor.pdbqt",
        "receptor_atoms": [(0.0, 0.0, 0.0)],
        "box_hash": "b" * 64,
        "receptor_hash": "a" * 64,
        "vina_version": "1.2.7",
        "platform_arch": "linux/amd64",
        "cache_root": str(cache_root),
        "worker_tmp_root": str(cache_root.parent / "workers"),
        "exhaustiveness": 8,
        "n_poses": 9,
        "timeout": 300.0,
    }


def _prepared(ligand_id: str = "ligand-1", smiles: str = "CCO") -> PreparedLigand:
    descriptors = DescriptorResult(
        canonical_smiles="CCO",
        molecular_weight=46.07,
        logp=-0.1,
        hbd=1,
        hba=1,
        heavy_atoms=3,
        pains=False,
        brenk=False,
        sa_score=1.0,
    )
    return PreparedLigand(
        ligand_id=ligand_id,
        global_seed=42,
        derived_seed=42,
        rdkit_seed=42,
        canonical_neutral_smiles=smiles,
        protonated_ph74_smiles=smiles,
        descriptors=descriptors,
        pdbqt=f"REMARK {ligand_id} {smiles}\nATOM      1 C   LIG A   1       0.000   0.000   0.000  0.00  0.00\n",
    )


def test_interrupted_cache_restore_resume_skips_vina(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dockseal import pipeline, pool

    calls = {"vina": 0}
    monkeypatch.setattr(
        pool, "prepare_ligand", lambda ligand_id, smiles, _seed: _prepared(ligand_id, smiles)
    )

    def fake_dock(*_args: object) -> SimpleNamespace:
        calls["vina"] += 1
        return SimpleNamespace(
            energy=-8.1,
            vina_result_remark="REMARK VINA RESULT: -8.100 0.000 0.000",
            docked_pdbqt="ATOM      1 C   LIG A   1       0.000   0.000   0.000  0.00  0.00\n",
            docked_sdf="DockSeal cache test\n$$$$\n",
        )

    monkeypatch.setattr(pool, "dock_ligand", fake_dock)
    monkeypatch.setattr(
        pool, "run_posebusters", lambda *_args: PoseBustersReport(True, {"test": True})
    )
    monkeypatch.setattr(pool, "rdkit_seed", lambda seed: seed)
    monkeypatch.setattr(
        "dockseal.pipeline._post_dock_sanity",
        lambda *_args: (True, 0.0, 1.0),
    )

    receptor_pdb = tmp_path / "receptor.pdb"
    receptor_pdb.write_text("receptor\n", encoding="utf-8")
    receptor_pdbqt = tmp_path / "receptor.pdbqt"
    receptor_pdbqt.write_text("receptor-pdbqt\n", encoding="utf-8")
    dataset_manifest = tmp_path / "dataset_manifest.json"
    dataset_manifest.write_text("{}\n", encoding="utf-8")
    ligands_path = tmp_path / "ligands.jsonl"
    input_ligands = [
        {"ligand_id": "ligand-1", "smiles": "CCO", "active": True},
        {"ligand_id": "ligand-2", "smiles": "CC", "active": False},
    ]
    ligands_path.write_text(
        "".join(json.dumps(record, sort_keys=True) + "\n" for record in input_ligands),
        encoding="utf-8",
    )
    receptor_pdb_sha = hashlib.sha256(receptor_pdb.read_bytes()).hexdigest()
    receptor_pdbqt_sha = hashlib.sha256(receptor_pdbqt.read_bytes()).hexdigest()
    dataset_manifest_sha = hashlib.sha256(dataset_manifest.read_bytes()).hexdigest()
    center = (0.0, 0.0, 0.0)
    size = (20.0, 20.0, 20.0)

    interrupted_output = tmp_path / "interrupted-output"
    cache_root = interrupted_output / ".dockseal_cache"
    initial_task = _worker_task(cache_root)
    initial_task.update(
        {
            "source": input_ligands[0],
            "center": center,
            "size": size,
            "receptor_pdb": str(receptor_pdb),
            "receptor_pdbqt": str(receptor_pdbqt),
            "box_hash": pool.canonical_box_hash(center, size),
            "receptor_hash": receptor_pdbqt_sha,
        }
    )
    first = pool._process_ligand(initial_task)
    assert first["cache_status"] == "miss"
    assert calls["vina"] == 1

    snapshot_root = tmp_path / "drive-snapshots"
    snapshot_cache(
        cache_root,
        snapshot_root,
        target_id="TP53",
        run_id="tp53_full",
        platform_arch="linux/amd64",
    )

    shutil.rmtree(cache_root)
    restored_output = tmp_path / "restored-output"
    restored = restore_latest_cache(
        snapshot_root,
        restored_output,
        target_id="TP53",
        run_id="tp53_full",
        platform_arch="linux/amd64",
    )
    assert restored is not None
    restored_cache_root, _snapshot_name = restored
    _check_output_directory(restored_output, resume=True)
    assert {path.name for path in restored_output.iterdir()} == {".dockseal_cache"}

    target = {
        "target_id": "TP53",
        "allowlist_id": "test-allowlist",
        "pack_sha256": "c" * 64,
        "box_center": center,
        "box_size": size,
        "receptor_pdb_sha256": receptor_pdb_sha,
        "receptor_pdbqt_sha256": receptor_pdbqt_sha,
        "receptor_sha256": receptor_pdbqt_sha,
        "dataset_sha256": "d" * 64,
        "dataset_manifest_sha256s": [dataset_manifest_sha],
    }
    config = {
        "target_id": "TP53",
        "files": {
            "ligands": str(ligands_path),
            "receptor_pdb": str(receptor_pdb),
            "receptor_pdbqt": str(receptor_pdbqt),
            "dataset_manifest": str(dataset_manifest),
        },
        "global_seed": 42,
        "ligand_count": 2,
        "active_count": 1,
        "inactive_count": 1,
        "run_id": "tp53_full",
        "timeout_seconds": 300,
        "exhaustiveness": 8,
        "num_modes": 9,
    }

    monkeypatch.setattr(pipeline, "verify_locked_environment", lambda _root: {"vina": "1.2.7"})
    monkeypatch.setattr(
        pipeline,
        "environment_info",
        lambda: {
            "platform": "linux",
            "arch": "x86_64",
            "platform_arch": "linux/amd64",
            "container_image_digest": "uncontainerized",
            "python_version": "3.11.16",
        },
    )
    monkeypatch.setattr(pipeline, "_receptor_atoms", lambda _path: [(0.0, 0.0, 0.0)])
    monkeypatch.setattr(pipeline, "validate_box_sanity", lambda *_args, **_kwargs: None)

    def inline_worker_results(tasks: list[dict[str, object]], _workers: int):
        for task in tasks:
            yield pool._process_ligand(task)

    monkeypatch.setattr(pipeline, "iter_worker_results", inline_worker_results)
    assert pipeline.run_pipeline(config, target, restored_output, cpu=1, resume=True) == 0
    assert calls["vina"] == 2
    generation = pipeline.resolve_generation_dir(restored_output)
    execution = json.loads((generation / "stage6_execution.json").read_text(encoding="utf-8"))
    assert execution["resume_requested"] is True
    assert execution["cache_hits"] == 1
    assert execution["cache_misses"] == 1
    assert (restored_output / ".dockseal_active").is_symlink()

    export_dir = tmp_path / "verified-export"
    export_dir.mkdir()
    for name in (
        "RESULT.md",
        "ranking_summary.csv",
        "metrics_overview.csv",
        "error_breakdown.csv",
    ):
        (export_dir / name).write_text(f"verified {name}\n", encoding="utf-8")
    archive_root = tmp_path / "drive-results"
    archive_dir = archive_verified_results(
        restored_output,
        export_dir,
        archive_root,
        target_id="TP53",
        run_id="tp53_full",
    )
    archive_manifest = json.loads((archive_dir / "archive.json").read_text(encoding="utf-8"))
    archived_paths = {record["path"] for record in archive_manifest["files"]}
    assert (archive_dir / "READY").is_file()
    assert "run/results.sqlite" in archived_paths
    assert "export/RESULT.md" in archived_paths
    assert all(
        ".dockseal_cache" not in path and ".dockseal_workers" not in path for path in archived_paths
    )


def test_corrupt_cache_snapshot_keeps_exit_50(tmp_path: Path) -> None:
    cache_root = tmp_path / "local-cache"
    snapshot_root = tmp_path / "drive-snapshots"
    cache_root.mkdir()
    key = CacheKey.create(
        receptor_hash="a" * 64,
        ligand_pdbqt_hash="b" * 64,
        box_hash="c" * 64,
        vina_version="1.2.7",
        seed=42,
        cpu_threads=1,
        platform_arch="linux/amd64",
    )
    cache = ContentAddressedCache(cache_root, "linux/amd64")
    cache.put(
        key,
        {
            "energy": -8.0,
            "vina_result_remark": "REMARK VINA RESULT: -8.000 0.000 0.000",
            "docked_pdbqt": "ATOM test",
            "docked_sdf": "SDF test\n$$$$\n",
            "runtime_sec": 0.5,
        },
    )
    snapshot_cache(
        cache_root,
        snapshot_root,
        target_id="TP53",
        run_id="tp53_full",
        platform_arch="linux/amd64",
    )
    entry_path = snapshot_root / "cache" / "linux" / "amd64" / "entries" / f"{key.digest}.json"
    entry = json.loads(entry_path.read_text(encoding="utf-8"))
    entry["payload"]["energy"] = -99.0
    entry_path.write_text(json.dumps(entry), encoding="utf-8")

    result = main(
        [
            "restore",
            "--snapshot-root",
            str(snapshot_root),
            "--output-dir",
            str(tmp_path / "restored-output"),
            "--target-id",
            "TP53",
            "--run-id",
            "tp53_full",
            "--platform-arch",
            "linux/amd64",
        ]
    )
    assert result == 50
    assert not (tmp_path / "restored-output").exists()


def test_restore_rejects_symlinked_snapshot_cache_path(tmp_path: Path) -> None:
    cache_root = tmp_path / "local-cache"
    snapshot_root = tmp_path / "drive-snapshots"
    cache_root.mkdir()
    key = CacheKey.create(
        receptor_hash="a" * 64,
        ligand_pdbqt_hash="b" * 64,
        box_hash="c" * 64,
        vina_version="1.2.7",
        seed=42,
        cpu_threads=1,
        platform_arch="linux/amd64",
    )
    ContentAddressedCache(cache_root, "linux/amd64").put(
        key,
        {
            "energy": -8.0,
            "vina_result_remark": "REMARK VINA RESULT: -8.000 0.000 0.000",
            "docked_pdbqt": "ATOM test",
            "docked_sdf": "SDF test\n$$$$\n",
            "runtime_sec": 0.5,
        },
    )
    snapshot_cache(
        cache_root,
        snapshot_root,
        target_id="TP53",
        run_id="tp53_full",
        platform_arch="linux/amd64",
    )

    cache_arch_dir = snapshot_root / "cache" / "linux"
    external_arch_dir = tmp_path / "external-linux"
    cache_arch_dir.rename(external_arch_dir)
    cache_arch_dir.symlink_to(external_arch_dir, target_is_directory=True)
    result = main(
        [
            "restore",
            "--snapshot-root",
            str(snapshot_root),
            "--output-dir",
            str(tmp_path / "restored-output"),
            "--target-id",
            "TP53",
            "--run-id",
            "tp53_full",
            "--platform-arch",
            "linux/amd64",
        ]
    )
    assert result == 50
    assert not (tmp_path / "restored-output").exists()


def test_snapshot_does_not_share_cache_between_architectures(tmp_path: Path) -> None:
    cache_root = tmp_path / "local-cache"
    snapshot_root = tmp_path / "drive-snapshots"
    cache_root.mkdir()
    snapshot_cache(
        cache_root,
        snapshot_root,
        target_id="TP53",
        run_id="tp53_full",
        platform_arch="linux/amd64",
    )
    with pytest.raises(SnapshotError, match="architecture"):
        restore_latest_cache(
            snapshot_root,
            tmp_path / "arm-output",
            target_id="TP53",
            run_id="tp53_full",
            platform_arch="linux/arm64",
        )


def test_colab_runner_notebook_is_valid_and_ordered() -> None:
    notebook_path = Path(__file__).parents[1] / "notebooks" / "dockseal_colab_pack_runner.ipynb"
    raw = notebook_path.read_text(encoding="utf-8")
    notebook = json.loads(raw)
    assert notebook["nbformat"] == 4
    assert notebook["nbformat_minor"] == 5
    cells = notebook["cells"]
    assert cells and cells[0]["cell_type"] == "markdown"
    markdown_text = "\n".join(
        "".join(cell["source"]) for cell in cells if cell["cell_type"] == "markdown"
    )
    code_text = "\n".join("".join(cell["source"]) for cell in cells if cell["cell_type"] == "code")
    required_sections = [f"## {number}." for number in range(1, 10)]
    section_positions = [markdown_text.index(section) for section in required_sections]
    assert section_positions == sorted(section_positions)
    for cell in cells:
        if cell["cell_type"] == "code":
            assert cell["execution_count"] is None
            assert cell["outputs"] == []
            ast.parse("".join(cell["source"]))
    assert ".dockseal_cache" in code_text
    assert '"uv", "sync", "--locked"' in code_text
    assert 'PYTHON = str(REPO / ".venv/bin/python")' in code_text
    assert 'RUN_DIR = Path("/content/dockseal_runs")' in code_text
    assert 'CACHE_DRIVE_ROOT = DRIVE_ROOT / "cache_snapshots"' in code_text
    assert "--resume" in code_text
    assert "--platform-arch" in code_text
    assert "MAX_RUNTIME_SECONDS = 12 * 60 * 60" in code_text
    assert "SNAPSHOT_INTERVAL_SECONDS = 15 * 60" in code_text
    assert "archive-results" in code_text
    assert '"export-csv"' in code_text
    assert "import sqlite3" not in code_text
    assert "results.sqlite" not in code_text
    assert ".dockseal_generations" in markdown_text
    assert "\u2014" not in raw
