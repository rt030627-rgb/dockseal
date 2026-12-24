"""Fail-closed benchmark execution for explicitly allowlisted targets."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

from dockseal.docking import validate_box_sanity
from dockseal.environment import verify_locked_environment
from dockseal.generation import (
    GenerationError,
    cleanup_stale_pointer_temps,
    copy_sqlite_database,
    create_generation_directory,
    publish_generation,
    resolve_generation_dir,
)
from dockseal.logging_io import assert_conservation, process_exit_code
from dockseal.manifest import (
    MANIFEST_SIDECAR,
    build_manifest,
    canonical_manifest_bytes,
    environment_info,
)
from dockseal.metrics import calculate_metrics
from dockseal.pool import canonical_box_hash, iter_worker_results
from dockseal.security import ConfigurationError
from dockseal.storage import SQLiteWriter
from dockseal.verification import sha256_file

_ALLOWED_OUTPUT_NAMES = {
    ".dockseal_cache",
    ".dockseal_active",
    ".dockseal_generations",
    ".dockseal_workers",
    "poses",
    "results.sqlite",
    "results.sqlite-shm",
    "results.sqlite-wal",
    "ligand_result.jsonl",
    "errors.jsonl",
    "benchmark_report.json",
    "run_manifest.json",
    "run_manifest.sha256",
    "stage6_execution.json",
}
_POSE_NAME = re.compile(r"ligand_[0-9]{5}\.(?:sdf|pdbqt)\Z")


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")


def _ligands_with_digest(path: Path, expected: int) -> tuple[list[dict[str, Any]], str]:
    try:
        raw = path.read_bytes()
        content = raw.decode("utf-8")
        records = json.loads(content) if path.suffix == ".json" else [
            json.loads(line) for line in content.splitlines() if line.strip()
        ]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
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
    return normalized_records, hashlib.sha256(raw).hexdigest()


def _ligands(path: Path, expected: int) -> list[dict[str, Any]]:
    records, _ = _ligands_with_digest(path, expected)
    return records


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


def _post_dock_sanity(
    sdf: str,
    receptor_atoms: list[tuple[float, float, float]],
    center: tuple[float, ...],
    size: tuple[float, ...],
) -> tuple[bool, float, float]:
    from rdkit import Chem

    molecule = Chem.MolFromMolBlock(sdf.split("$$$$")[0], removeHs=False)
    if molecule is None or not molecule.GetNumConformers():
        raise ValueError("Cannot parse docked SDF for pocket sanity")
    conformer = molecule.GetConformer()
    coords = [
        tuple(conformer.GetAtomPosition(atom.GetIdx()))
        for atom in molecule.GetAtoms()
        if atom.GetAtomicNum() > 1
    ]
    if not coords:
        raise ValueError("Docked molecule has no heavy atoms")
    centroid = tuple(sum(point[i] for point in coords) / len(coords) for i in range(3))
    distance_to_center = math.dist(centroid, center)
    min_distance = min(math.dist(point, receptor) for point in coords for receptor in receptor_atoms)
    boundary_fraction = sum(
        any(abs(point[i] - center[i]) >= size[i] / 2 - 1.0 for i in range(3)) for point in coords
    ) / len(coords)
    return min_distance <= 6.0 and boundary_fraction <= 0.2, distance_to_center, min_distance


def _check_output_directory(output: Path, resume: bool) -> None:
    if output.exists() and not output.is_dir():
        raise ConfigurationError(f"Output path is not a directory: {output}")
    if not output.exists():
        return
    if resume:
        try:
            cleanup_stale_pointer_temps(output)
        except GenerationError as error:
            raise ConfigurationError(str(error)) from error
    entries = list(output.iterdir())
    if entries and not resume:
        raise ConfigurationError(f"Output directory is not empty: {output}")
    if resume:
        unexpected = sorted(path.name for path in entries if path.name not in _ALLOWED_OUTPUT_NAMES)
        if unexpected:
            raise ConfigurationError(f"Resume output contains unrecognized files: {unexpected}")
        try:
            resolve_generation_dir(output)
        except GenerationError as error:
            raise ConfigurationError(str(error)) from error
        pose_dir = output / "poses"
        if pose_dir.exists() or pose_dir.is_symlink():
            if not pose_dir.is_dir():
                raise ConfigurationError("Resume poses path must be a directory")
            for path in pose_dir.iterdir():
                if path.is_dir() or not _POSE_NAME.fullmatch(path.name):
                    raise ConfigurationError(f"Resume poses contains an unrecognized item: {path.name}")


def _input_signature(
    *,
    allowlist_id: str,
    pack_sha256: str,
    target_id: str,
    input_hashes: dict[str, Any],
    global_seed: int,
    cpu: int,
    exhaustiveness: int,
    n_poses: int,
    target_box: dict[str, tuple[float, ...]],
    platform_arch: str,
) -> str:
    signature_fields = {
        "allowlist_id": allowlist_id,
        "pack_sha256": pack_sha256,
        "target_id": target_id,
        "inputs": input_hashes,
        "global_seed": global_seed,
        "vina_cpu_per_worker": cpu,
        "vina_exhaustiveness": exhaustiveness,
        "vina_num_modes": n_poses,
        "target_box": target_box,
        "platform_arch": platform_arch,
    }
    encoded = json.dumps(signature_fields, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def run_pipeline(
    config: dict[str, Any],
    target: dict[str, Any],
    output: Path,
    cpu: int,
    workers: int = 1,
    resume: bool = False,
) -> int:
    """Execute the configured allowlisted receptor with parallel workers and a parent writer."""
    if isinstance(cpu, bool) or not isinstance(cpu, int) or cpu < 1:
        raise ConfigurationError("--cpu must be a positive integer")
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ConfigurationError("--workers must be a positive integer")
    _check_output_directory(output, resume)
    root = Path(__file__).resolve().parents[2]
    versions = verify_locked_environment(root)
    try:
        files = config["files"]
        ligand_path = Path(files["ligands"])
        receptor_pdb = Path(files["receptor_pdb"])
        receptor_pdbqt = Path(files["receptor_pdbqt"])
        dataset_manifest_path = Path(files["dataset_manifest"]) if files.get("dataset_manifest") else None
        if config["target_id"].casefold() != target["target_id"].casefold():
            raise ValueError("Configuration target_id does not match the authorized allowlist target")
        allowlist_id = target["allowlist_id"]
        target_pack_sha256 = target["pack_sha256"]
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
        if not math.isfinite(timeout) or timeout <= 0 or exhaustiveness < 1 or n_poses < 1:
            raise ValueError("timeout_seconds, exhaustiveness, and num_modes must be positive")
        for path, key in ((receptor_pdb, "receptor_pdb_sha256"), (receptor_pdbqt, "receptor_pdbqt_sha256")):
            if sha256_file(path) != target[key]:
                raise ValueError(f"{key} does not match the allowlisted structure")
        if sha256_file(receptor_pdbqt) != target["receptor_sha256"]:
            raise ValueError("receptor_sha256 does not match the allowlisted structure")
        if dataset_manifest_path is None:
            raise ValueError("files.dataset_manifest is required for the allowlisted dataset pin")
        dataset_manifest_sha256 = sha256_file(dataset_manifest_path)
        accepted_dataset_hashes = {target["dataset_sha256"], *target["dataset_manifest_sha256s"]}
        if dataset_manifest_sha256 not in accepted_dataset_hashes:
            raise ValueError("dataset_manifest SHA-256 does not match an allowlisted dataset pin")
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ConfigurationError(f"Invalid benchmark configuration: {error}") from error

    records, ligands_sha256 = _ligands_with_digest(ligand_path, expected_count)
    expected_ligands_sha256 = config.get("expected_ligands_sha256")
    if expected_ligands_sha256 is not None:
        if (
            not isinstance(expected_ligands_sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", expected_ligands_sha256) is None
        ):
            raise ConfigurationError("expected_ligands_sha256 must be a lowercase SHA-256 digest")
        if ligands_sha256 != expected_ligands_sha256:
            raise ConfigurationError("Ligand data SHA-256 does not match its pinned dataset manifest")
    input_actives = sum(record["active"] is True for record in records)
    input_inactives = len(records) - input_actives
    if expected_active_count is not None and input_actives != expected_active_count:
        raise ConfigurationError(f"Expected {expected_active_count} active ligands, found {input_actives}")
    if expected_inactive_count is not None and input_inactives != expected_inactive_count:
        raise ConfigurationError(f"Expected {expected_inactive_count} inactive ligands, found {input_inactives}")
    receptor_atoms = _receptor_atoms(receptor_pdb)
    validate_box_sanity(receptor_atoms, center, minimum_heavy_atoms=10)

    environment = environment_info()
    environment["installed_versions"] = versions
    platform_arch = environment["platform_arch"]
    input_hashes: dict[str, Any] = {
        "ligands_sha256": ligands_sha256,
        "receptor_sha256": sha256_file(receptor_pdb),
        "receptor_pdbqt_sha256": sha256_file(receptor_pdbqt),
        "allowlist_pack_sha256": target_pack_sha256,
        "pocket_box": {"center": center, "size": size},
    }
    input_hashes["dataset_manifest_sha256"] = dataset_manifest_sha256
    signature = _input_signature(
        allowlist_id=allowlist_id,
        pack_sha256=target_pack_sha256,
        target_id=config["target_id"],
        input_hashes=input_hashes,
        global_seed=global_seed,
        cpu=cpu,
        exhaustiveness=exhaustiveness,
        n_poses=n_poses,
        target_box={"center": center, "size": size},
        platform_arch=platform_arch,
    )
    counts = {
        "input_ligands": len(records),
        "input_actives": input_actives,
        "input_inactives": input_inactives,
        "prep_succeeded": 0,
        "prep_failed": 0,
        "dock_succeeded": 0,
        "dock_failed": 0,
        "posebusters_failed": 0,
    }
    manifest = build_manifest(
        run_id=run_id,
        target_id=config["target_id"],
        allowlist_id=allowlist_id,
        input_hashes=input_hashes,
        environment=environment,
        determinism={
            "global_seed": global_seed,
            "vina_cpu_per_worker": cpu,
            "vina_exhaustiveness": exhaustiveness,
            "vina_num_modes": n_poses,
            "score_rounding_decimals": 2,
            "ef1_cutoff_rule": ef1_cutoff_rule,
            "parallel_workers": workers,
        },
        counts=counts,
    )
    manifest["stage6_input_signature"] = signature
    cache_root = output / ".dockseal_cache"
    worker_tmp_root = output / ".dockseal_workers"
    box_hash = canonical_box_hash(center, size)
    receptor_hash = sha256_file(receptor_pdbqt)
    tasks = [
        {
            "index": index,
            "source": source,
            "global_seed": global_seed,
            "cpu": cpu,
            "center": center,
            "size": size,
            "receptor_pdb": str(receptor_pdb),
            "receptor_pdbqt": str(receptor_pdbqt),
            "receptor_atoms": receptor_atoms,
            "box_hash": box_hash,
            "receptor_hash": receptor_hash,
            "vina_version": versions["vina"],
            "platform_arch": platform_arch,
            "cache_root": str(cache_root),
            "worker_tmp_root": str(worker_tmp_root),
            "exhaustiveness": exhaustiveness,
            "n_poses": n_poses,
            "timeout": timeout,
        }
        for index, source in enumerate(records, 1)
    ]

    try:
        previous_generation = resolve_generation_dir(output) if resume else None
        generation = create_generation_directory(output)
        if resume and previous_generation is not None:
            copy_sqlite_database(previous_generation / "results.sqlite", generation / "results.sqlite")
    except GenerationError as error:
        raise ConfigurationError(str(error)) from error
    pose_dir = generation / "poses"
    results: list[dict[str, Any] | None] = [None] * len(records)
    indexed_errors: list[tuple[int, int, dict[str, Any]]] = []
    cache_hits = 0
    cache_misses = 0
    database_path = generation / "results.sqlite"
    with SQLiteWriter(database_path) as writer:
        previous_run_ids = writer.list_run_ids()
        previous_manifest = writer.get_run_manifest(run_id)
        if previous_run_ids and not resume:
            raise ConfigurationError("Output database already contains a run; use --resume for the same inputs")
        if resume and any(existing_id != run_id for existing_id in previous_run_ids):
            raise ConfigurationError("Resume database contains a different run_id")
        if resume and previous_manifest is not None:
            if previous_manifest.get("stage6_input_signature") != signature:
                raise ConfigurationError("Resume inputs or deterministic settings differ from the stored run")
        elif resume and previous_run_ids:
            raise ConfigurationError("Resume database lacks a Stage6 input signature")
        writer.upsert_run(run_id, manifest["created_at_utc"], manifest)
        writer.commit()

        for worker_result in iter_worker_results(tasks, workers):
            index = worker_result["index"]
            row = worker_result["result"]
            results[index - 1] = row
            ligand_id = row["ligand_id"]
            row_errors = worker_result["errors"]
            for local_index, error in enumerate(row_errors):
                indexed_errors.append((index, local_index, error))
            if worker_result["pose_sdf"] is not None:
                stem = f"ligand_{index:05d}"
                (pose_dir / f"{stem}.sdf").write_text(worker_result["pose_sdf"], encoding="utf-8")
                (pose_dir / f"{stem}.pdbqt").write_text(worker_result["pose_pdbqt"], encoding="utf-8")
            for key, value in worker_result["counts"].items():
                counts[key] += value
            if worker_result["cache_status"] == "hit":
                cache_hits += 1
            elif worker_result["cache_status"] == "miss":
                cache_misses += 1
            writer.upsert_ligand(run_id, ligand_id, row["record_status"], row, row.get("failure_reason"))
            writer.replace_ligand_errors(run_id, ligand_id, row_errors)
            writer.commit()
            print(f"Completed ligand {index}/{len(records)}: {ligand_id} {row['record_status']}", flush=True)

        final_results = [row for row in results if row is not None]
        if len(final_results) != len(records):
            raise RuntimeError("Worker pool did not return every ligand result")
        assert_conservation(
            counts["input_ligands"],
            counts["prep_succeeded"],
            counts["prep_failed"],
            counts["dock_succeeded"],
            counts["dock_failed"],
        )
        errors = [error for _, _, error in sorted(indexed_errors, key=lambda item: (item[0], item[1]))]
        scored = [row for row in final_results if row.get("record_status") == "OK"]
        benchmark = calculate_metrics(scored, known_active_ligand_id=known_active_ligand_id)
        benchmark["population"].update(
            {
                "input_n": len(records),
                "input_actives": input_actives,
                "input_inactives": input_inactives,
                "ranking_eligible_actives": sum(row["active"] is True for row in scored),
                "ef1_cutoff_rule": ef1_cutoff_rule,
            }
        )
        benchmark["exclusions"] = {
            "all_input": len(records),
            "ranking_eligible": len(scored),
            "rule": "exclude failed preparation/docking, failed PoseBusters, and pocket-sanity warnings",
        }
        cache_attempts = cache_hits + cache_misses
        execution_report = {
            "worker_pool": "ProcessPoolExecutor",
            "workers": workers,
            "cpu_threads_per_vina_worker": cpu,
            "resume_requested": resume,
            "cache_architecture_scope": platform_arch,
            "cache_attempts": cache_attempts,
            "cache_hits": cache_hits,
            "cache_misses": cache_misses,
            "cache_hit_rate": cache_hits / cache_attempts if cache_attempts else None,
            "sqlite_writer": "parent_process_only",
            "worker_tmpdir_scope": "per_worker_and_per_ligand",
        }
        _write_jsonl(generation / "ligand_result.jsonl", final_results)
        _write_jsonl(generation / "errors.jsonl", errors)
        _write_json(generation / "benchmark_report.json", benchmark)
        _write_json(generation / "stage6_execution.json", execution_report)
        manifest["counts"] = counts
        manifest["artifact_sha256"] = {
            name: sha256_file(generation / name)
            for name in ("ligand_result.jsonl", "errors.jsonl", "benchmark_report.json", "stage6_execution.json")
        }
        manifest_bytes = canonical_manifest_bytes(manifest)
        (generation / "run_manifest.json").write_bytes(manifest_bytes)
        (generation / MANIFEST_SIDECAR).write_text(
            hashlib.sha256(manifest_bytes).hexdigest() + "\n", encoding="ascii"
        )
        writer.upsert_run(run_id, manifest["created_at_utc"], manifest)
        writer.commit()
    try:
        publish_generation(output, generation)
    except GenerationError as error:
        raise ConfigurationError(str(error)) from error
    return int(process_exit_code(counts["input_ligands"], counts["dock_succeeded"]))
