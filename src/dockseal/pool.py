"""ProcessPoolExecutor workers for isolated, deterministic ligand processing."""

from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Any

from dockseal.cache import CacheKey, ContentAddressedCache
from dockseal.docking import DockingConfig, DockingError, dock_ligand
from dockseal.exit_codes import FailureReason
from dockseal.posebusters_gate import run_posebusters
from dockseal.prep import PreparationError, prepare_ligand, rdkit_seed


def _process_ligand(task: dict[str, Any]) -> dict[str, Any]:
    """Prepare, dock or load from cache, and validate one ligand.

    Workers return structured results and pose bytes only. The parent process
    owns every final pose write and the single SQLite writer.
    """
    from dockseal.pipeline import _post_dock_sanity

    index = task["index"]
    source = task["source"]
    ligand_id = source["ligand_id"]
    result: dict[str, Any] = {
        "ligand_id": ligand_id,
        "input_smiles": source["smiles"],
        "active": source["active"],
    }
    errors: list[dict[str, Any]] = []
    counts = {"prep_succeeded": 0, "prep_failed": 0, "dock_succeeded": 0, "dock_failed": 0, "posebusters_failed": 0}

    try:
        prepared = prepare_ligand(ligand_id, source["smiles"], task["global_seed"])
    except PreparationError as error:
        counts["prep_failed"] += 1
        result.update({"record_status": "FAILED", "failure_reason": error.reason.value})
        errors.append({"ligand_id": ligand_id, "failure_reason": error.reason.value, "message": str(error)})
        return {"index": index, "result": result, "errors": errors, "counts": counts, "cache_status": "not_applicable", "pose_sdf": None, "pose_pdbqt": None}

    counts["prep_succeeded"] += 1
    result.update(
        {
            "canonical_smiles": prepared.canonical_neutral_smiles,
            "protonated_smiles": prepared.protonated_ph74_smiles,
            "descriptors": asdict(prepared.descriptors),
            "derived_seed": prepared.derived_seed,
            "rdkit_seed": prepared.rdkit_seed,
        }
    )
    seed = rdkit_seed(prepared.derived_seed) or 1
    cache_key = CacheKey.create(
        receptor_hash=task["receptor_hash"],
        ligand_pdbqt_hash=hashlib.sha256(prepared.pdbqt.encode("utf-8")).hexdigest(),
        box_hash=task["box_hash"],
        vina_version=task["vina_version"],
        seed=seed,
        cpu_threads=task["cpu"],
        platform_arch=task["platform_arch"],
    )
    cache = ContentAddressedCache(Path(task["cache_root"]), task["platform_arch"])
    docking_payload = cache.get(cache_key)
    cache_status = "hit" if docking_payload is not None else "miss"
    dock_config = DockingConfig(
        receptor_pdbqt=Path(task["receptor_pdbqt"]),
        center=tuple(task["center"]),
        box_size=tuple(task["size"]),
        cpu=task["cpu"],
        seed=seed,
        exhaustiveness=task["exhaustiveness"],
        n_poses=task["n_poses"],
        timeout_seconds=task["timeout"],
    )
    if docking_payload is None:
        start = time.monotonic()
        try:
            docked = dock_ligand(prepared.pdbqt, dock_config)
        except DockingError as error:
            counts["dock_failed"] += 1
            reason = error.reason.value if error.reason.value in (FailureReason.DOCKING_TIMEOUT.value, FailureReason.DOCKING_EMPTY_OUTPUT.value) else FailureReason.DOCKING_EMPTY_OUTPUT.value
            result.update({"record_status": "FAILED", "failure_reason": reason})
            errors.append({"ligand_id": ligand_id, "failure_reason": reason, "message": str(error)})
            return {"index": index, "result": result, "errors": errors, "counts": counts, "cache_status": cache_status, "pose_sdf": None, "pose_pdbqt": None}
        docking_payload = {
            "energy": docked.energy,
            "vina_result_remark": docked.vina_result_remark,
            "docked_pdbqt": docked.docked_pdbqt,
            "docked_sdf": docked.docked_sdf,
            "runtime_sec": time.monotonic() - start,
        }
        cache.put(cache_key, docking_payload)

    counts["dock_succeeded"] += 1
    worker_root = Path(task["worker_tmp_root"]) / f"worker-{os.getpid()}"
    worker_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"ligand-{index:05d}-", dir=worker_root) as temporary:
        sdf_path = Path(temporary) / "docked.sdf"
        sdf_path.write_text(docking_payload["docked_sdf"], encoding="utf-8")
        receptor_pdb = Path(task["receptor_pdb"])
        sane, center_distance, receptor_distance = _post_dock_sanity(
            docking_payload["docked_sdf"], task["receptor_atoms"], tuple(task["center"]), tuple(task["size"])
        )
        pose = run_posebusters(sdf_path, receptor_pdb)

    warnings: list[str] = []
    if not sane:
        warnings.append(FailureReason.POCKET_SANITY_FAILED.value)
    if pose.passed is not True:
        counts["posebusters_failed"] += 1
        warnings.append(FailureReason.POSEBUSTERS_FAILED.value)
    result["docking"] = {
        "best_affinity_kcal_mol": docking_payload["energy"],
        "vina_result_remark": docking_payload["vina_result_remark"],
        "ligand_efficiency_kcal_mol_ha": docking_payload["energy"] / prepared.descriptors.heavy_atoms,
        "cpu_threads": task["cpu"],
        "vina_seed": seed,
        "pocket_distance_to_center_A": center_distance,
        "receptor_min_distance_A": receptor_distance,
        "posebusters_passed": pose.passed,
        "posebusters_checks": pose.checks,
        "runtime_sec": docking_payload["runtime_sec"],
    }
    result["warnings"] = warnings
    result["record_status"] = "OK" if not warnings else "OK_FLAGGED"
    result["failure_reason"] = warnings[0] if warnings else None
    for warning in warnings:
        errors.append(
            {
                "ligand_id": ligand_id,
                "failure_reason": warning,
                "message": pose.error if warning == FailureReason.POSEBUSTERS_FAILED.value and pose.error else warning,
            }
        )
    return {
        "index": index,
        "result": result,
        "errors": errors,
        "counts": counts,
        "cache_status": cache_status,
        "pose_sdf": docking_payload["docked_sdf"],
        "pose_pdbqt": docking_payload["docked_pdbqt"],
    }


def iter_worker_results(tasks: list[dict[str, Any]], workers: int) -> Iterator[dict[str, Any]]:
    """Yield completed worker results while preserving a single parent process."""
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError("workers must be a positive integer")
    with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn")) as executor:
        future_to_index = {executor.submit(_process_ligand, task): task["index"] for task in tasks}
        for future in as_completed(future_to_index):
            result = future.result()
            if result["index"] != future_to_index[future]:
                raise RuntimeError("worker returned a mismatched input index")
            yield result


def canonical_box_hash(center: tuple[float, ...], size: tuple[float, ...]) -> str:
    """Return a stable SHA256 over the docking-box center and dimensions."""
    encoded = json.dumps({"center": center, "size": size}, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


__all__ = ["canonical_box_hash", "iter_worker_results"]
