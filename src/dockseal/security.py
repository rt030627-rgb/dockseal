"""Default-deny target authorization with wheel-safe, pinned benchmark packs."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from dockseal.exit_codes import ProcessExitCode

ALLOWLIST_SCHEMA_VERSION = "1.1.0"
PACK_HASH_FIELDS = (
    "target_id",
    "pdb_id",
    "chain",
    "box_center",
    "box_size",
    "receptor_sha256",
    "receptor_pdb_sha256",
    "receptor_pdbqt_sha256",
    "dataset_sha256",
    "dataset_manifest_sha256s",
)
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
RESTRICTED_TERMS = re.compile(
    r"\b(?:pathogen|pathogenic|virulence|toxin|toxins|controlled\s+drug|"
    r"controlled\s+substance|narcotic)\b",
    re.IGNORECASE,
)


class SecurityDeniedError(Exception):
    """Raised when a target is not safe and explicitly allowlisted."""

    exit_code = ProcessExitCode.SECURITY_DENIED


class ConfigurationError(Exception):
    """Raised when an allowlist or configuration is malformed."""

    exit_code = ProcessExitCode.CONFIG_INVALID


def contains_restricted_term(value: str) -> bool:
    normalized = re.sub(r"[_-]+", " ", value)
    return RESTRICTED_TERMS.search(normalized) is not None


def canonical_pack_bytes(entry: Mapping[str, Any]) -> bytes:
    """Serialize the security-relevant pack fields into stable UTF-8 bytes."""
    payload = {field: entry[field] for field in PACK_HASH_FIELDS}
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def pack_sha256(entry: Mapping[str, Any]) -> str:
    """Compute the composite digest for pinned target, receptor, box, and dataset."""
    return hashlib.sha256(canonical_pack_bytes(entry)).hexdigest()


def _validate_hash(value: Any, field: str) -> None:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ConfigurationError(f"Allowlist {field} must be a lowercase SHA-256 digest")


def _validate_vector(value: Any, field: str, *, positive: bool = False) -> None:
    if not isinstance(value, list) or len(value) != 3:
        raise ConfigurationError(f"Allowlist {field} must contain three numbers")
    if any(isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item) for item in value):
        raise ConfigurationError(f"Allowlist {field} must contain finite numbers")
    if positive and any(item <= 0 for item in value):
        raise ConfigurationError(f"Allowlist {field} dimensions must be positive")


def _validate_target_entry(entry: Any, index: int) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise ConfigurationError(f"Allowlist target at index {index} must be an object")
    required = (*PACK_HASH_FIELDS, "pack_sha256")
    missing = [field for field in required if field not in entry]
    if missing:
        raise ConfigurationError(f"Allowlist target at index {index} is missing fields: {missing}")
    for field in ("target_id", "pdb_id", "chain"):
        if not isinstance(entry[field], str) or not entry[field].strip():
            raise ConfigurationError(f"Allowlist target {field} must be a non-empty string")
    if entry.get("protein_chain", entry["chain"]) != entry["chain"]:
        raise ConfigurationError(f"Allowlist target {entry['target_id']} chain pins disagree")
    _validate_vector(entry["box_center"], "box_center")
    _validate_vector(entry["box_size"], "box_size", positive=True)
    for field in ("receptor_sha256", "receptor_pdb_sha256", "receptor_pdbqt_sha256", "dataset_sha256", "pack_sha256"):
        _validate_hash(entry[field], field)
    if entry["receptor_sha256"] != entry["receptor_pdbqt_sha256"]:
        raise ConfigurationError(f"Allowlist target {entry['target_id']} receptor pins disagree")
    dataset_variants = entry["dataset_manifest_sha256s"]
    if not isinstance(dataset_variants, list):
        raise ConfigurationError("Allowlist dataset_manifest_sha256s must be an array")
    for value in dataset_variants:
        _validate_hash(value, "dataset_manifest_sha256s entry")
    if len(dataset_variants) != len(set(dataset_variants)):
        raise ConfigurationError(f"Allowlist target {entry['target_id']} has duplicate dataset pins")
    try:
        expected = pack_sha256(entry)
    except (KeyError, TypeError, ValueError) as error:
        raise ConfigurationError(f"Cannot compute pack digest for {entry['target_id']}: {error}") from error
    if entry["pack_sha256"] != expected:
        raise ConfigurationError(f"Allowlist target {entry['target_id']} pack_sha256 mismatch")
    return entry


def _validate_allowlist(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("targets"), list):
        raise ConfigurationError("Target allowlist must contain a targets array")
    if data.get("schema_version") != ALLOWLIST_SCHEMA_VERSION:
        raise ConfigurationError(f"Target allowlist schema_version must be {ALLOWLIST_SCHEMA_VERSION}")
    if not isinstance(data.get("allowlist_id"), str) or not data["allowlist_id"].strip():
        raise ConfigurationError("Target allowlist must contain a non-empty allowlist_id")
    seen: set[str] = set()
    for index, target in enumerate(data["targets"]):
        entry = _validate_target_entry(target, index)
        key = entry["target_id"].casefold()
        if key in seen:
            raise ConfigurationError(f"Target allowlist contains duplicate target_id {entry['target_id']!r}")
        seen.add(key)
    return data


def _read_allowlist(path: Path | None) -> tuple[bytes, str]:
    explicit = path
    if explicit is None:
        override = os.environ.get("DOCKSEAL_ALLOWLIST")
        if override:
            explicit = Path(override)
    if explicit is not None:
        try:
            return explicit.read_bytes(), str(explicit)
        except FileNotFoundError as error:
            raise SecurityDeniedError("Target allowlist is missing; default-deny applies") from error
        except OSError as error:
            raise ConfigurationError(f"Cannot read target allowlist: {explicit}") from error
    try:
        resource = resources.files("dockseal").joinpath("allowlist.json")
        return resource.read_bytes(), "packaged dockseal/allowlist.json"
    except (FileNotFoundError, ModuleNotFoundError, OSError) as error:
        raise SecurityDeniedError("Packaged target allowlist is missing; default-deny applies") from error


def load_allowlist(path: Path | None = None) -> dict[str, Any]:
    raw, source = _read_allowlist(path)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ConfigurationError(f"Target allowlist is not valid UTF-8 JSON: {source}") from error
    return _validate_allowlist(data)


def authorize_target(
    target_id: str,
    allowlist: dict[str, Any] | Path | None = None,
) -> dict[str, Any]:
    if not isinstance(target_id, str) or not target_id.strip():
        raise ConfigurationError("target_id must be a non-empty string")
    if contains_restricted_term(target_id):
        raise SecurityDeniedError("Target identifier matches a restricted-use keyword")

    entries = load_allowlist(allowlist) if allowlist is None or isinstance(allowlist, Path) else _validate_allowlist(allowlist)
    for entry in entries["targets"]:
        searchable = " ".join(
            str(entry.get(field, "")) for field in ("target_id", "pdb_id", "description", "keywords")
        )
        if contains_restricted_term(searchable):
            raise SecurityDeniedError("Allowlist entry contains a restricted-use keyword")
        if entry["target_id"].casefold() == target_id.casefold():
            return {**entry, "allowlist_id": entries["allowlist_id"]}

    raise SecurityDeniedError(f"Target {target_id!r} is not explicitly allowlisted")
