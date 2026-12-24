"""Serial, fail-closed benchmark execution for explicitly allowlisted targets."""

from __future__ import annotations

import json
import math
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from dockseal.docking import DockingConfig, DockingError, dock_ligand, validate_box_sanity
from dockseal.environment import verify_locked_environment
from dockseal.exit_codes import FailureReason
from dockseal.logging_io import assert_conservation, process_exit_code
from dockseal.manifest import build_manifest, environment_info
from dockseal.metrics import calculate_metrics
from dockseal.posebusters_gate import run_posebusters
from dockseal.prep import PreparationError, prepare_ligand, rdkit_seed
from dockseal.security import ConfigurationError
from dockseal.storage import SQLiteWriter
from dockseal.verification import sha256_file


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")


def _ligands(path: Path, expected: int) -> list[dict[str, Any]]:
    try:
        content = path.read_text(encoding="utf-8")
        records = json.loads(content) if path.suffix == ".json" else [
            json.loads(line) for line in content.splitlines() if line.strip()
        ]
    except (OSError, json.JSONDecodeError) as error:
        raise ConfigurationError(f"Cannot load ligand data: {error}") from error
    if not isinstance(records, list):
        raise ConfigurationError("Ligand data must contain a list of records")
    if len(records) != expected:
        raise ConfigurationError(f"Expected {expected} ligands, found {len(records)}")
    seen: set[str] = set()
    normalized_records: list[dict[str, Any]] = []
    for source_row in records:
        row = dict(source_row) if isinstance(source_row, dict) else source_row
        if not isinstance(row, dict):
            raise ConfigurationError("Every ligand record must be an object")
        label = row.get("label")
        if label is not None:
            if label not in ("active", "inactive"):
                raise ConfigurationError("Ligand label must be 'active' or 'inactive'")
            from_label = label == "active"
            if "active" in row and row["active"] is not from_label:
                raise ConfigurationError("Ligand active value conflicts with its label")
            row["active"] = from_label
        ligand_id, smiles, active = row.get("ligand_id"), row.get("smiles"), row.get("active")
        if not isinstance(ligand_id, str) or not ligand_id or ligand_id in seen:
            raise ConfigurationError("Ligand IDs must be unique nonempty strings")
        if not isinstance(smiles, str) or not smiles or not isinstance(active, bool):
            raise ConfigurationError("Ligands require SMILES strings and boolean active labels")
        seen.add(ligand_id)
        normalized_records.append(row)
    return normalized_records


def _receptor_atoms(path: Path) -> list[tuple[float, float, float]]:
    points = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("ATOM  "):
                continue
            element = line[76:78].strip().upper()
            if element in ("H", "D"):
                continue
            points.append((float(line[30:38]), float(line[38:46]), float(line[46:54])))
    except (OSError, ValueError) as error:
        raise ConfigurationError(f"Cannot parse receptor coordinates: {error}") from error
    if not points:
        raise ConfigurationError("The receptor contains no heavy protein atoms")
    return points


def _post_dock_sanity(sdf: str, receptor_atoms: list[tuple[float, float, float]], center: tuple[float, ...], size: tuple[float, ...]) -> tuple[bool, float, float]:
    from rdkit import Chem
    molecule = Chem.MolFromMolBlock(sdf.split("$$$$")[0], removeHs=False)
    if molecule is None or not molecule.GetNumConformers():
        raise ValueError("Cannot parse docked SDF for pocket sanity")
    conformer = molecule.GetConformer()
    coords = [tuple(conformer.GetAtomPosition(atom.GetIdx())) for atom in molecule.GetAtoms() if atom.GetAtomicNum() > 1]
    if not coords:
        raise ValueError("Docked molecule has no heavy atoms")
    centroid = tuple(sum(point[i] for point in coords) / len(coords) for i in range(3))
    distance_to_center = math.dist(centroid, center)
    min_distance = min(math.dist(point, receptor) for point in coords for receptor in receptor_atoms)
    boundary_fraction = sum(
        any(abs(point[i] - center[i]) >= size[i] / 2 - 1.0 for i in range(3))
        for point in coords
    ) / len(coords)
    return min_distance <= 6.0 and boundary_fraction <= 0.2, distance_to_center, min_distance


def run_pipeline(config: dict[str, Any], target: dict[str, Any], output: Path, cpu: int) -> int:
    """Execute only the configured, digest-verified receptor bound to target."""
    root = Path(__file__).resolve().parents[2]
    versions = verify_locked_environment(root)
    try:
        files = config["files"]
        ligand_path = Path(files["ligands"])
        receptor_pdb = Path(files["receptor_pdb"])
        receptor_pdbqt = Path(files["receptor_pdbqt"])
        dataset_manifest_path = Path(files["dataset_manifest"]) if files.get("dataset_manifest") else None
        center = tuple(float(x) for x in target["box_center"])
        size = tuple(float(x) for x in target["box_size"])
        global_seed = config["global_seed"]
        expected_count = config["ligand_count"]
        expected_active_count = config.get("active_count")
        expected_inactive_count = config.get("inactive_count")
        run_id = config.get("run_id", "dockseal-tiny")
        ef1_cutoff_rule = config.get("ef1_cutoff_rule", "floor")
        known_active_ligand_id = config.get("known_active_ligand_id")
        timeout = float(config.get("timeout_seconds", 300))
        exhaustiveness = int(config.get("exhaustiveness", 8))
        n_poses = int(config.get("num_modes", 9))
        if type(global_seed) is not int or type(expected_count) is not int or expected_count < 1:
            raise ValueError("global_seed and ligand_count must be integers")
        if any(value is not None and (type(value) is not int or value < 0) for value in (expected_active_count, expected_inactive_count)):
            raise ValueError("active_count and inactive_count must be nonnegative integers")
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("run_id must be a non-empty string")
        if ef1_cutoff_rule != "floor":
            raise ValueError("ef1_cutoff_rule must be 'floor'")
        if known_active_ligand_id is not None and (not isinstance(known_active_ligand_id, str) or not known_active_ligand_id):
            raise ValueError("known_active_ligand_id must be a non-empty string when configured")
        if len(center) != 3 or len(size) != 3 or any(not math.isfinite(x) for x in center + size):
            raise ValueError("target box must contain finite 3D coordinates")
        if any(x <= 0 for x in size):
            raise ValueError("target box dimensions must be positive")
        for path, key in ((receptor_pdb, "receptor_pdb_sha256"), (receptor_pdbqt, "receptor_pdbqt_sha256")):
            if sha256_file(path) != target[key]:
                raise ValueError(f"{key} does not match the allowlisted structure")
        dataset_manifest_sha256 = sha256_file(dataset_manifest_path) if dataset_manifest_path is not None else None
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ConfigurationError(f"Invalid benchmark configuration: {error}") from error
    records = _ligands(ligand_path, expected_count)
    input_actives = sum(record["active"] is True for record in records)
    input_inactives = len(records) - input_actives
    if expected_active_count is not None and input_actives != expected_active_count:
        raise ConfigurationError(f"Expected {expected_active_count} active ligands, found {input_actives}")
    if expected_inactive_count is not None and input_inactives != expected_inactive_count:
        raise ConfigurationError(f"Expected {expected_inactive_count} inactive ligands, found {input_inactives}")
    receptor_atoms = _receptor_atoms(receptor_pdb)
    validate_box_sanity(receptor_atoms, center, minimum_heavy_atoms=10)
    if output.exists() and any(output.iterdir()):
        raise ConfigurationError(f"Output directory is not empty: {output}")
    output.mkdir(parents=True, exist_ok=True)
    pose_dir = output / "poses"
    pose_dir.mkdir()
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    counts = {"input_ligands": len(records), "input_actives": input_actives, "input_inactives": input_inactives, "prep_succeeded": 0, "prep_failed": 0, "dock_succeeded": 0, "dock_failed": 0, "posebusters_failed": 0}
    for index, source in enumerate(records, 1):
        ligand_id = source["ligand_id"]
        result: dict[str, Any] = {"ligand_id": ligand_id, "input_smiles": source["smiles"], "active": source["active"]}
        failure: tuple[str, str] | None = None
        try:
            prepared = prepare_ligand(ligand_id, source["smiles"], global_seed)
        except PreparationError as error:
            counts["prep_failed"] += 1
            failure = (error.reason.value, str(error))
        else:
            counts["prep_succeeded"] += 1
            result.update({"canonical_smiles": prepared.canonical_neutral_smiles, "protonated_smiles": prepared.protonated_ph74_smiles, "descriptors": asdict(prepared.descriptors), "derived_seed": prepared.derived_seed, "rdkit_seed": prepared.rdkit_seed})
            dock_config = DockingConfig(receptor_pdbqt=receptor_pdbqt, center=center, box_size=size, cpu=cpu, seed=rdkit_seed(prepared.derived_seed) or 1, exhaustiveness=exhaustiveness, n_poses=n_poses, timeout_seconds=timeout)
            start = time.monotonic()
            try:
                docked = dock_ligand(prepared.pdbqt, dock_config)
            except DockingError as error:
                counts["dock_failed"] += 1
                reason = error.reason.value if error.reason.value in (FailureReason.DOCKING_TIMEOUT.value, FailureReason.DOCKING_EMPTY_OUTPUT.value) else FailureReason.DOCKING_EMPTY_OUTPUT.value
                failure = (reason, str(error))
            else:
                counts["dock_succeeded"] += 1
                stem = f"ligand_{index:05d}"
                sdf_path = pose_dir / f"{stem}.sdf"
                sdf_path.write_text(docked.docked_sdf, encoding="utf-8")
                (pose_dir / f"{stem}.pdbqt").write_text(docked.docked_pdbqt, encoding="utf-8")
                sane, center_distance, receptor_distance = _post_dock_sanity(docked.docked_sdf, receptor_atoms, center, size)
                pose = run_posebusters(sdf_path, receptor_pdb)
                warnings: list[str] = []
                if not sane:
                    warnings.append(FailureReason.POCKET_SANITY_FAILED.value)
                if pose.passed is not True:
                    counts["posebusters_failed"] += 1
                    warnings.append(FailureReason.POSEBUSTERS_FAILED.value)
                result["docking"] = {"best_affinity_kcal_mol": docked.energy, "vina_result_remark": docked.vina_result_remark, "ligand_efficiency_kcal_mol_ha": docked.energy / prepared.descriptors.heavy_atoms, "cpu_threads": cpu, "vina_seed": dock_config.seed, "pocket_distance_to_center_A": center_distance, "receptor_min_distance_A": receptor_distance, "posebusters_passed": pose.passed, "posebusters_checks": pose.checks, "runtime_sec": time.monotonic() - start}
                result["warnings"] = warnings
                result["record_status"] = "OK" if not warnings else "OK_FLAGGED"
                result["failure_reason"] = warnings[0] if warnings else None
                for warning in warnings:
                    errors.append({"ligand_id": ligand_id, "failure_reason": warning, "message": pose.error if warning == FailureReason.POSEBUSTERS_FAILED.value and pose.error else warning})
        if failure is not None:
            result.update({"record_status": "FAILED", "failure_reason": failure[0]})
            errors.append({"ligand_id": ligand_id, "failure_reason": failure[0], "message": failure[1]})
        results.append(result)
        print(f"Completed ligand {index}/{len(records)}: {ligand_id} {result['record_status']}", flush=True)
    assert_conservation(counts["input_ligands"], counts["prep_succeeded"], counts["prep_failed"], counts["dock_succeeded"], counts["dock_failed"])
    scored = [row for row in results if row.get("record_status") == "OK"]
    benchmark = calculate_metrics(scored, known_active_ligand_id=known_active_ligand_id)
    benchmark["population"].update({"input_n": len(records), "input_actives": input_actives, "input_inactives": input_inactives, "ranking_eligible_actives": sum(row["active"] is True for row in scored), "ef1_cutoff_rule": ef1_cutoff_rule})
    benchmark["exclusions"] = {"all_input": len(records), "ranking_eligible": len(scored), "rule": "exclude failed preparation/docking, failed PoseBusters, and pocket-sanity warnings"}
    _write_jsonl(output / "ligand_result.jsonl", results)
    _write_jsonl(output / "errors.jsonl", errors)
    _write_json(output / "benchmark_report.json", benchmark)
    environment = environment_info()
    environment["installed_versions"] = versions
    input_hashes = {"ligands_sha256": sha256_file(ligand_path), "receptor_sha256": sha256_file(receptor_pdb), "receptor_pdbqt_sha256": sha256_file(receptor_pdbqt), "pocket_box": {"center": center, "size": size}}
    if dataset_manifest_sha256 is not None:
        input_hashes["dataset_manifest_sha256"] = dataset_manifest_sha256
    manifest = build_manifest(run_id=run_id, target_id=config["target_id"], allowlist_id="academic-safe-targets-v1", input_hashes=input_hashes, environment=environment, determinism={"global_seed": global_seed, "vina_cpu_per_worker": cpu, "vina_exhaustiveness": exhaustiveness, "vina_num_modes": n_poses, "score_rounding_decimals": 2, "ef1_cutoff_rule": ef1_cutoff_rule}, counts=counts)
    manifest["artifact_sha256"] = {name: sha256_file(output / name) for name in ("ligand_result.jsonl", "errors.jsonl", "benchmark_report.json")}
    _write_json(output / "run_manifest.json", manifest)
    with SQLiteWriter(output / "results.sqlite") as writer:
        writer.add_run(manifest["run_id"], manifest["created_at_utc"], manifest)
        for row in results:
            writer.add_ligand(manifest["run_id"], row["ligand_id"], row["record_status"], row, row["failure_reason"])
        for row in errors:
            writer.add_error(manifest["run_id"], row["failure_reason"], row, row["ligand_id"])
    return int(process_exit_code(counts["input_ligands"], counts["dock_succeeded"]))
