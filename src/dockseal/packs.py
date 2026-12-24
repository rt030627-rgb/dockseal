"""Validated target packs whose self-reported approval is never trusted."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from dockseal.security import (
    PACK_HASH_FIELDS,
    ConfigurationError,
    SecurityDeniedError,
    authorize_target,
    contains_restricted_term,
    pack_sha256,
)
from dockseal.verification import sha256_file

PACK_SCHEMA_VERSION = "1.0.0"
_REQUIRED_PACK_FILES = ("pack.yaml", "dataset_manifest.json", "README.md")
_REQUIRED_INPUT_FILES = ("ligands", "receptor_pdb", "receptor_pdbqt")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_RUN_FIELDS = {
    "run_id",
    "global_seed",
    "timeout_seconds",
    "exhaustiveness",
    "num_modes",
    "ef1_cutoff_rule",
    "known_active_ligand_id",
}


@dataclass(frozen=True)
class PackBundle:
    """A structurally validated pack, not an owner-authorized execution."""

    root: Path
    pins: dict[str, Any]
    files: dict[str, str]
    run: dict[str, Any]
    dataset_manifest: dict[str, Any]


def _require_sha256(value: Any, field: str) -> None:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ConfigurationError(f"Pack {field} must be a lowercase 64-character SHA-256 digest")


def _require_vector(value: Any, field: str, *, positive: bool = False) -> None:
    if not isinstance(value, list) or len(value) != 3:
        raise ConfigurationError(f"Pack {field} must contain exactly three numbers")
    if any(
        isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item)
        for item in value
    ):
        raise ConfigurationError(f"Pack {field} must contain finite numbers")
    if positive and any(item <= 0 for item in value):
        raise ConfigurationError(f"Pack {field} dimensions must be positive")


def _validate_manifest_hash_fields(value: Any, prefix: str = "dataset_manifest") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            field = f"{prefix}.{key}"
            if key == "sha256" or key.endswith("_sha256"):
                _require_sha256(item, field)
            else:
                _validate_manifest_hash_fields(item, field)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _validate_manifest_hash_fields(item, f"{prefix}[{index}]")


def _read_required_pack_file(root: Path, name: str) -> Path:
    path = root / name
    if path.is_symlink() or not path.is_file():
        raise ConfigurationError(f"Pack requires a regular {name} file")
    return path


def _read_dataset_manifest(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ConfigurationError(f"Pack dataset_manifest.json is not readable UTF-8 JSON: {error}") from error
    if not isinstance(data, dict):
        raise ConfigurationError("Pack dataset_manifest.json root must be an object")
    _validate_manifest_hash_fields(data)
    target_id = data.get("target_id")
    if not isinstance(target_id, str) or not target_id.strip():
        raise ConfigurationError("Pack dataset manifest must define a non-empty target_id")
    counts = data.get("expected_counts")
    if not isinstance(counts, dict):
        raise ConfigurationError("Pack dataset manifest must define expected_counts")
    for field in ("total", "active", "inactive"):
        value = counts.get(field)
        if type(value) is not int or value < 0:
            raise ConfigurationError(f"Pack expected_counts.{field} must be a nonnegative integer")
    if counts["total"] < 1 or counts["active"] + counts["inactive"] != counts["total"]:
        raise ConfigurationError("Pack expected ligand counts must be positive and conserved")
    ligand_digest = data.get("ligand_jsonl_sha256")
    _require_sha256(ligand_digest, "dataset_manifest.ligand_jsonl_sha256")
    observed = data.get("observed_counts")
    if observed is not None and observed != counts:
        raise ConfigurationError("Pack observed_counts disagree with expected_counts")
    return data


def _validate_run_settings(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigurationError("Pack run settings must be an object")
    unknown = sorted(set(value) - _RUN_FIELDS)
    if unknown:
        raise ConfigurationError(f"Pack run settings contain unsupported fields: {unknown}")
    run = dict(value)
    if "run_id" in run and (not isinstance(run["run_id"], str) or not run["run_id"].strip()):
        raise ConfigurationError("Pack run_id must be a non-empty string")
    if "global_seed" in run and type(run["global_seed"]) is not int:
        raise ConfigurationError("Pack global_seed must be an integer")
    for field in ("exhaustiveness", "num_modes"):
        if field in run and (type(run[field]) is not int or run[field] < 1):
            raise ConfigurationError(f"Pack {field} must be a positive integer")
    if "timeout_seconds" in run:
        value = run["timeout_seconds"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigurationError("Pack timeout_seconds must be a positive number")
        if not math.isfinite(value) or value <= 0:
            raise ConfigurationError("Pack timeout_seconds must be a positive number")
    if "ef1_cutoff_rule" in run and run["ef1_cutoff_rule"] != "floor":
        raise ConfigurationError("Pack ef1_cutoff_rule must be 'floor'")
    if "known_active_ligand_id" in run and (
        not isinstance(run["known_active_ligand_id"], str)
        or not run["known_active_ligand_id"]
    ):
        raise ConfigurationError("Pack known_active_ligand_id must be a non-empty string")
    return run


def load_pack(pack_dir: Path) -> PackBundle:
    """Validate pack schema and hashes without implying execution approval."""
    try:
        root = pack_dir.expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise ConfigurationError(f"Cannot resolve pack directory: {error}") from error
    if not root.is_dir():
        raise ConfigurationError("Pack path must be a directory")
    pack_path = _read_required_pack_file(root, "pack.yaml")
    manifest_path = _read_required_pack_file(root, "dataset_manifest.json")
    _read_required_pack_file(root, "README.md")
    try:
        document = yaml.safe_load(pack_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ConfigurationError(f"Pack pack.yaml is not readable UTF-8 YAML: {error}") from error
    if not isinstance(document, dict):
        raise ConfigurationError("Pack pack.yaml root must be an object")
    if document.get("schema_version") != PACK_SCHEMA_VERSION:
        raise ConfigurationError(f"Pack schema_version must be {PACK_SCHEMA_VERSION}")

    pins = document.get("pins")
    if not isinstance(pins, dict):
        raise ConfigurationError("Pack must define a pins object")
    required_pins = (*PACK_HASH_FIELDS, "pack_sha256")
    missing = sorted(set(required_pins) - set(pins))
    if missing:
        raise ConfigurationError(f"Pack pins are missing fields: {missing}")
    for field in ("target_id", "pdb_id", "chain"):
        if not isinstance(pins[field], str) or not pins[field].strip():
            raise ConfigurationError(f"Pack {field} must be a non-empty string")
    if contains_restricted_term(pins["target_id"]):
        raise SecurityDeniedError("Target identifier matches a restricted-use keyword")
    _require_vector(pins["box_center"], "box_center")
    _require_vector(pins["box_size"], "box_size", positive=True)
    for field in (
        "receptor_sha256",
        "receptor_pdb_sha256",
        "receptor_pdbqt_sha256",
        "dataset_sha256",
        "pack_sha256",
    ):
        _require_sha256(pins[field], field)
    if pins["receptor_sha256"] != pins["receptor_pdbqt_sha256"]:
        raise ConfigurationError("Pack receptor_sha256 and receptor_pdbqt_sha256 disagree")
    dataset_variants = pins["dataset_manifest_sha256s"]
    if not isinstance(dataset_variants, list):
        raise ConfigurationError("Pack dataset_manifest_sha256s must be an array")
    for index, digest in enumerate(dataset_variants):
        _require_sha256(digest, f"dataset_manifest_sha256s[{index}]")
    if len(dataset_variants) != len(set(dataset_variants)):
        raise ConfigurationError("Pack dataset_manifest_sha256s contains duplicates")
    try:
        computed_pack_sha256 = pack_sha256(pins)
    except (KeyError, TypeError, ValueError) as error:
        raise ConfigurationError(f"Cannot compute pack digest: {error}") from error
    if pins["pack_sha256"] != computed_pack_sha256:
        raise ConfigurationError("Pack pack_sha256 does not match its pinned fields")

    dataset_manifest = _read_dataset_manifest(manifest_path)
    if dataset_manifest["target_id"].casefold() != pins["target_id"].casefold():
        raise ConfigurationError("Pack target_id disagrees with dataset_manifest.json")
    accepted_manifest_hashes = {pins["dataset_sha256"], *dataset_variants}
    try:
        manifest_digest = sha256_file(manifest_path)
    except OSError as error:
        raise ConfigurationError(f"Cannot hash pack dataset_manifest.json: {error}") from error
    if manifest_digest not in accepted_manifest_hashes:
        raise ConfigurationError("Pack dataset_manifest.json digest does not match its dataset pin")

    files = document.get("files")
    if not isinstance(files, dict):
        raise ConfigurationError("Pack must define a files object")
    missing_files = sorted(set(_REQUIRED_INPUT_FILES) - set(files))
    unknown_files = sorted(set(files) - set(_REQUIRED_INPUT_FILES))
    if missing_files or unknown_files:
        raise ConfigurationError(
            f"Pack files must contain exactly {_REQUIRED_INPUT_FILES}; missing={missing_files}, "
            f"unsupported={unknown_files}"
        )
    for field in _REQUIRED_INPUT_FILES:
        if not isinstance(files[field], str) or not files[field].strip():
            raise ConfigurationError(f"Pack files.{field} must be a non-empty path")

    run = _validate_run_settings(document.get("run"))
    return PackBundle(
        root=root,
        pins={field: pins[field] for field in required_pins},
        files={field: files[field] for field in _REQUIRED_INPUT_FILES},
        run=run,
        dataset_manifest=dataset_manifest,
    )


def authorize_pack(bundle: PackBundle, allowlist: Path | None = None) -> dict[str, Any]:
    """Require every security pin to match an owner-approved allowlist entry."""
    approved = authorize_target(bundle.pins["target_id"], allowlist)
    for field in (*PACK_HASH_FIELDS, "pack_sha256"):
        if bundle.pins[field] != approved[field]:
            raise SecurityDeniedError(f"Pack pin {field} differs from the owner allowlist")
    return approved


def build_run_config(bundle: PackBundle) -> dict[str, Any]:
    """Resolve pack inputs into the existing pipeline's configuration contract."""
    paths: dict[str, str] = {}
    for field, value in bundle.files.items():
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = bundle.root / path
        paths[field] = str(path.resolve())
    counts = bundle.dataset_manifest["expected_counts"]
    run_id = bundle.run.get("run_id", f"dockseal-{bundle.pins['target_id']}-pack")
    config: dict[str, Any] = {
        "target_id": bundle.pins["target_id"],
        "run_id": run_id,
        "global_seed": bundle.run.get("global_seed", 42),
        "ligand_count": counts["total"],
        "active_count": counts["active"],
        "inactive_count": counts["inactive"],
        "ef1_cutoff_rule": bundle.run.get("ef1_cutoff_rule", "floor"),
        "expected_ligands_sha256": bundle.dataset_manifest["ligand_jsonl_sha256"],
        "files": {
            **paths,
            "dataset_manifest": str(bundle.root / "dataset_manifest.json"),
        },
    }
    for field in ("timeout_seconds", "exhaustiveness", "num_modes", "known_active_ligand_id"):
        if field in bundle.run:
            config[field] = bundle.run[field]
    return config


def verify_pack_input_files(bundle: PackBundle, config: dict[str, Any]) -> None:
    """Check actual run inputs against the manifest and allowlist before execution."""
    paths = config["files"]
    expected_hashes = {
        "ligands": bundle.dataset_manifest["ligand_jsonl_sha256"],
        "receptor_pdb": bundle.pins["receptor_pdb_sha256"],
        "receptor_pdbqt": bundle.pins["receptor_pdbqt_sha256"],
    }
    for field, expected in expected_hashes.items():
        path = Path(paths[field])
        if not path.is_file():
            raise ConfigurationError(f"Pack input file does not exist: files.{field}")
        try:
            actual = sha256_file(path)
        except OSError as error:
            raise ConfigurationError(f"Cannot hash pack input files.{field}: {error}") from error
        if actual != expected:
            raise ConfigurationError(f"Pack input files.{field} SHA-256 does not match its approved pin")
    if expected_hashes["receptor_pdbqt"] != bundle.pins["receptor_sha256"]:
        raise ConfigurationError("Pack receptor_sha256 does not match receptor_pdbqt input")
