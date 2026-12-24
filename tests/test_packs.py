from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml

from dockseal.cli import main
from dockseal.security import ALLOWLIST_SCHEMA_VERSION, pack_sha256


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_pack_yaml(pack_dir: Path, document: dict[str, Any]) -> None:
    (pack_dir / "pack.yaml").write_text(
        yaml.safe_dump(document, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )


def _refresh_pack_digest(document: dict[str, Any]) -> None:
    document["pins"]["pack_sha256"] = pack_sha256(document["pins"])


def _create_pack(tmp_path: Path) -> tuple[Path, Path, dict[str, Any]]:
    pack_dir = tmp_path / "pack"
    pack_dir.mkdir()
    ligand_path = pack_dir / "ligands.jsonl"
    ligand_path.write_text(
        json.dumps(
            {"active": True, "label": "active", "ligand_id": "L1", "smiles": "C"},
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    receptor_pdb = pack_dir / "receptor.pdb"
    receptor_pdb.write_bytes(b"test receptor pdb\n")
    receptor_pdbqt = pack_dir / "receptor.pdbqt"
    receptor_pdbqt.write_bytes(b"test receptor pdbqt\n")
    dataset_manifest = {
        "target_id": "SAFE_BENCHMARK",
        "dataset": "synthetic pack test fixture",
        "expected_counts": {"total": 1, "active": 1, "inactive": 0},
        "observed_counts": {"total": 1, "active": 1, "inactive": 0},
        "ligand_jsonl_sha256": _sha256(ligand_path),
    }
    manifest_path = pack_dir / "dataset_manifest.json"
    manifest_path.write_text(json.dumps(dataset_manifest, sort_keys=True) + "\n", encoding="utf-8")
    (pack_dir / "README.md").write_text("Synthetic test pack.\n", encoding="utf-8")

    pins: dict[str, Any] = {
        "target_id": "SAFE_BENCHMARK",
        "pdb_id": "1ABC",
        "chain": "A",
        "box_center": [1.0, 2.0, 3.0],
        "box_size": [20.0, 20.0, 20.0],
        "receptor_sha256": _sha256(receptor_pdbqt),
        "receptor_pdb_sha256": _sha256(receptor_pdb),
        "receptor_pdbqt_sha256": _sha256(receptor_pdbqt),
        "dataset_sha256": _sha256(manifest_path),
        "dataset_manifest_sha256s": [],
    }
    pins["pack_sha256"] = pack_sha256(pins)
    document: dict[str, Any] = {
        "schema_version": "1.0.0",
        "pins": pins,
        "files": {
            "ligands": "ligands.jsonl",
            "receptor_pdb": "receptor.pdb",
            "receptor_pdbqt": "receptor.pdbqt",
        },
        "run": {"run_id": "pack-test", "global_seed": 42},
    }
    _write_pack_yaml(pack_dir, document)

    allowlist_path = tmp_path / "allowlist.json"
    allowlist_entry = {
        **pins,
        "protein_chain": "A",
        "description": "Synthetic allowlisted test fixture",
    }
    allowlist = {
        "allowlist_id": "pack-test-owner-allowlist",
        "schema_version": ALLOWLIST_SCHEMA_VERSION,
        "targets": [allowlist_entry],
    }
    allowlist_path.write_text(json.dumps(allowlist, sort_keys=True) + "\n", encoding="utf-8")
    return pack_dir, allowlist_path, document


def _run_pack(pack_dir: Path, allowlist_path: Path) -> int:
    return main(
        [
            "run",
            "--pack",
            str(pack_dir),
            "--allowlist",
            str(allowlist_path),
            "--out",
            str(pack_dir.parent / "run-output"),
        ]
    )


def test_pack_validate_checks_schema_and_hashes_without_granting_approval(tmp_path: Path) -> None:
    pack_dir, _, _ = _create_pack(tmp_path)

    assert main(["pack", "validate", str(pack_dir)]) == 0


def test_run_pack_connects_validated_config_to_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack_dir, allowlist_path, _ = _create_pack(tmp_path)
    captured: dict[str, Any] = {}

    def fake_run_pipeline(
        config: dict[str, Any],
        target: dict[str, Any],
        output: Path,
        cpu: int,
        workers: int = 1,
        resume: bool = False,
    ) -> int:
        captured.update(
            config=config,
            target=target,
            output=output,
            cpu=cpu,
            workers=workers,
            resume=resume,
        )
        return 0

    monkeypatch.setattr("dockseal.pipeline.run_pipeline", fake_run_pipeline)
    assert _run_pack(pack_dir, allowlist_path) == 0
    assert captured["config"]["target_id"] == "SAFE_BENCHMARK"
    assert captured["config"]["ligand_count"] == 1
    assert captured["config"]["expected_ligands_sha256"] == _sha256(pack_dir / "ligands.jsonl")
    assert captured["config"]["files"]["dataset_manifest"] == str(
        pack_dir / "dataset_manifest.json"
    )
    assert captured["target"]["pack_sha256"] == pack_sha256(captured["target"])


@pytest.mark.parametrize(
    "tamper", ["box", "pdb", "chain", "receptor", "dataset", "unlisted", "self_approval"]
)
def test_run_pack_denies_pins_changed_outside_owner_allowlist(
    tmp_path: Path, tamper: str
) -> None:
    pack_dir, allowlist_path, document = _create_pack(tmp_path)
    pins = document["pins"]
    if tamper == "box":
        pins["box_center"] = [4.0, 2.0, 3.0]
    elif tamper == "pdb":
        pins["pdb_id"] = "9ZZZ"
    elif tamper == "chain":
        pins["chain"] = "B"
    elif tamper == "receptor":
        pins["receptor_sha256"] = "f" * 64
        pins["receptor_pdbqt_sha256"] = "f" * 64
    elif tamper == "dataset":
        manifest_path = pack_dir / "dataset_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["revision"] = "tampered-but-self-consistent"
        manifest_path.write_text(json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8")
        pins["dataset_sha256"] = _sha256(manifest_path)
    elif tamper == "unlisted":
        pins["target_id"] = "UNLISTED_BENCHMARK"
        manifest_path = pack_dir / "dataset_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["target_id"] = pins["target_id"]
        manifest_path.write_text(json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8")
        pins["dataset_sha256"] = _sha256(manifest_path)
    elif tamper == "self_approval":
        pins["chain"] = "B"
        document["approved"] = True
    _refresh_pack_digest(document)
    _write_pack_yaml(pack_dir, document)

    assert main(["pack", "validate", str(pack_dir)]) == 0
    assert _run_pack(pack_dir, allowlist_path) == 10


def test_pack_validate_rejects_malformed_box_and_stale_pack_hash(tmp_path: Path) -> None:
    pack_dir, _, document = _create_pack(tmp_path)
    document["pins"]["box_size"] = [20.0, 20.0]
    _refresh_pack_digest(document)
    _write_pack_yaml(pack_dir, document)
    assert main(["pack", "validate", str(pack_dir)]) == 11

    document["pins"]["box_size"] = [20.0, 20.0, 20.0]
    _refresh_pack_digest(document)
    document["pins"]["chain"] = "B"
    _write_pack_yaml(pack_dir, document)
    assert main(["pack", "validate", str(pack_dir)]) == 11

    document["pins"]["chain"] = "A"
    document["pins"]["receptor_sha256"] = "bad-digest"
    document["pins"]["receptor_pdbqt_sha256"] = "bad-digest"
    _refresh_pack_digest(document)
    _write_pack_yaml(pack_dir, document)
    assert main(["pack", "validate", str(pack_dir)]) == 11


def test_run_pack_rejects_actual_ligand_file_that_differs_from_manifest(tmp_path: Path) -> None:
    pack_dir, allowlist_path, _ = _create_pack(tmp_path)
    (pack_dir / "ligands.jsonl").write_text("{}\n", encoding="utf-8")
    assert _run_pack(pack_dir, allowlist_path) == 11


def test_installed_wheel_loads_allowlist_outside_repository(tmp_path: Path) -> None:
    uv = shutil.which("uv")
    assert uv is not None, "uv is required for the wheel-resource test"
    repo_root = Path(__file__).resolve().parents[1]
    wheel_dir = tmp_path / "wheel"
    wheel_dir.mkdir()
    built = subprocess.run(
        [uv, "build", "--wheel", "--out-dir", str(wheel_dir)],
        cwd=repo_root,
        check=False,
        capture_output=True,
        text=True,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    wheels = list(wheel_dir.glob("dockseal-*.whl"))
    assert len(wheels) == 1

    installed = tmp_path / "installed"
    installed.mkdir()
    with zipfile.ZipFile(wheels[0]) as archive:
        archive.extractall(installed)
    assert (installed / "dockseal" / "allowlist.json").is_file()
    code = (
        "import json; from importlib import resources; "
        "data=json.loads(resources.files('dockseal').joinpath('allowlist.json').read_text()); "
        "assert {item['target_id'] for item in data['targets']} == {'TP53', 'ESR_antago'}"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(installed)
    checked = subprocess.run(
        [sys.executable, "-S", "-c", code],
        cwd=tmp_path,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr
