"""Run-manifest construction, validation, and environment matching."""

from __future__ import annotations

import os
import platform
import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

SCHEMA_VERSION = "1.1.0"
REQUIRED_ENVIRONMENT_FIELDS = ("platform", "arch")
REQUIRED_DETERMINISM_FIELDS = (
    "vina_cpu_per_worker",
    "score_rounding_decimals",
    "ranking_tiebreaker",
)
REQUIRED_DESCRIPTOR_POLICY = (
    "physchem_computed_on",
    "docking_performed_on",
    "posebusters_input",
)
MANIFEST_SIDECAR = "run_manifest.sha256"


def canonical_manifest_bytes(manifest: Mapping[str, Any]) -> bytes:
    """Serialize a manifest using the H0 canonical UTF-8/LF byte contract."""
    encoded = json.dumps(
        manifest,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    return encoded + b"\n"


def manifest_sha256(manifest: Mapping[str, Any]) -> str:
    """Return the SHA-256 of :func:`canonical_manifest_bytes`."""
    return hashlib.sha256(canonical_manifest_bytes(manifest)).hexdigest()


class EnvironmentMismatchError(RuntimeError):
    """Raised when installed versions differ from the pinned environment."""


class ManifestValidationError(ValueError):
    """Raised when a run manifest lacks required reproducibility fields."""


def environment_info() -> dict[str, str]:
    system = platform.system().lower()
    machine = platform.machine().lower()
    architecture = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, machine)
    return {
        "platform": system,
        "arch": machine,
        "platform_arch": f"{system}/{architecture}",
        "container_image_digest": os.environ.get("DOCKSEAL_CONTAINER_DIGEST", "uncontainerized"),
        "python_version": platform.python_version(),
    }


def build_manifest(
    *,
    run_id: str,
    target_id: str,
    allowlist_id: str,
    input_hashes: Mapping[str, str] | None = None,
    environment: Mapping[str, str] | None = None,
    determinism: Mapping[str, Any] | None = None,
    counts: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    env = dict(environment or environment_info())
    det = {
        "global_seed": 42,
        "vina_seed": 42,
        "vina_exhaustiveness": 8,
        "vina_num_modes": 9,
        "vina_cpu_per_worker": 1,
        "score_rounding_decimals": 2,
        "manifest_self_digest": "sha256_canonical_utf8_lf_v1",
        "ef1_cutoff_rule": "floor",
        "ranking_tiebreaker": ["best_affinity_kcal_mol_rounded", "ligand_id"],
        "roc_auc_score_contract": "rounded_score_with_half_credit_for_ties",
        "null_1_mw_order": "descending_molecular_weight_then_ligand_id",
    }
    det.update(determinism or {})
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "created_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "security_gate": {
            "allowlist_id": allowlist_id,
            "target_id": target_id,
            "target_class": "public_benchmark",
            "passed": True,
        },
        "environment": env,
        "determinism": det,
        "inputs": dict(input_hashes or {}),
        "descriptor_policy": {
            "physchem_computed_on": "canonical_neutral",
            "docking_performed_on": "protonated_ph74",
            "posebusters_input": "docked_protonated_ph74_sdf_with_receptor",
        },
        "counts": dict(counts or {}),
    }
    validate_manifest(manifest)
    return manifest


def validate_manifest(manifest: Mapping[str, Any]) -> None:
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise ManifestValidationError(f"schema_version must be {SCHEMA_VERSION}")
    if not isinstance(manifest.get("run_id"), str) or not manifest["run_id"]:
        raise ManifestValidationError("run_id must be a non-empty string")

    security_gate = manifest.get("security_gate")
    if not isinstance(security_gate, Mapping) or security_gate.get("passed") is not True:
        raise ManifestValidationError("security_gate.passed must be true")

    environment = manifest.get("environment")
    if not isinstance(environment, Mapping):
        raise ManifestValidationError("environment must be an object")
    missing_environment = [key for key in REQUIRED_ENVIRONMENT_FIELDS if key not in environment]
    if missing_environment:
        raise ManifestValidationError(f"environment is missing required fields: {missing_environment}")

    determinism = manifest.get("determinism")
    if not isinstance(determinism, Mapping):
        raise ManifestValidationError("determinism must be an object")
    missing_determinism = [key for key in REQUIRED_DETERMINISM_FIELDS if key not in determinism]
    if missing_determinism:
        raise ManifestValidationError(f"determinism is missing required fields: {missing_determinism}")

    descriptor_policy = manifest.get("descriptor_policy")
    if not isinstance(descriptor_policy, Mapping):
        raise ManifestValidationError("descriptor_policy must be an object")
    missing_policy = [key for key in REQUIRED_DESCRIPTOR_POLICY if key not in descriptor_policy]
    if missing_policy:
        raise ManifestValidationError(f"descriptor_policy is missing required fields: {missing_policy}")


def verify_lockfile_versions(expected: Mapping[str, str], actual: Mapping[str, str]) -> None:
    mismatches = {
        name: (expected.get(name), actual.get(name))
        for name in expected
        if expected.get(name) != actual.get(name)
    }
    if mismatches:
        detail = ", ".join(
            f"{name}: expected={pinned!r}, installed={installed!r}"
            for name, (pinned, installed) in sorted(mismatches.items())
        )
        raise EnvironmentMismatchError(f"Installed versions do not match lockfile: {detail}")
