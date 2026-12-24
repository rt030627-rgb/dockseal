"""Content-addressed, integrity-checked docking result cache."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dockseal.exit_codes import ProcessExitCode

_CACHE_SCHEMA_VERSION = 1
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_PLATFORM_ARCH = re.compile(r"^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*$")


class CacheCorruptError(RuntimeError):
    """Raised when a cache entry exists but fails validation or integrity checks."""

    exit_code = ProcessExitCode.CACHE_CORRUPT


class CacheKey:
    """The deterministic identity of one docking computation."""

    _FIELD_NAMES = (
        "receptor_hash",
        "ligand_pdbqt_hash",
        "box_hash",
        "vina_version",
        "seed",
        "cpu_threads",
        "platform_arch",
    )

    def __init__(self, fields: Mapping[str, Any]) -> None:
        self._fields = dict(fields)
        self._digest = _digest_json(self._fields)

    @classmethod
    def create(
        cls,
        *,
        receptor_hash: str,
        ligand_pdbqt_hash: str,
        box_hash: str,
        vina_version: str,
        seed: int,
        cpu_threads: int,
        platform_arch: str,
    ) -> CacheKey:
        fields = {
            "receptor_hash": receptor_hash,
            "ligand_pdbqt_hash": ligand_pdbqt_hash,
            "box_hash": box_hash,
            "vina_version": vina_version,
            "seed": seed,
            "cpu_threads": cpu_threads,
            "platform_arch": platform_arch,
        }
        _validate_key_fields(fields)
        return cls(fields)

    @property
    def digest(self) -> str:
        """Return the lowercase SHA256 digest of the canonical key fields."""
        return self._digest

    @property
    def fields(self) -> dict[str, Any]:
        """Return a copy of the canonical key fields."""
        return dict(self._fields)


def _digest_json(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def _validate_key_fields(fields: Mapping[str, Any]) -> None:
    if set(fields) != set(CacheKey._FIELD_NAMES):
        raise ValueError("cache key fields are incomplete or unexpected")
    for field in ("receptor_hash", "ligand_pdbqt_hash", "box_hash"):
        value = fields[field]
        if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
            raise ValueError(f"{field} must be a lowercase SHA256 hex digest")
    if not isinstance(fields["vina_version"], str) or not fields["vina_version"].strip():
        raise ValueError("vina_version must be a non-empty string")
    for field in ("seed", "cpu_threads"):
        value = fields[field]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{field} must be a non-negative integer")
    if fields["cpu_threads"] < 1:
        raise ValueError("cpu_threads must be a positive integer")
    platform_arch = fields["platform_arch"]
    if not isinstance(platform_arch, str) or _PLATFORM_ARCH.fullmatch(platform_arch) is None:
        raise ValueError("platform_arch must have the form platform/architecture")


class ContentAddressedCache:
    """Store cache entries beneath an architecture-specific directory."""

    def __init__(self, root: Path, platform_arch: str) -> None:
        if not isinstance(root, Path):
            raise TypeError("root must be a Path")
        if not isinstance(platform_arch, str) or _PLATFORM_ARCH.fullmatch(platform_arch) is None:
            raise ValueError("platform_arch must have the form platform/architecture")
        self.root = root
        self.platform_arch = platform_arch
        self._storage = root / platform_arch / "entries"

    def _path(self, key: CacheKey) -> Path:
        if not isinstance(key, CacheKey):
            raise TypeError("key must be a CacheKey")
        if key.fields["platform_arch"] != self.platform_arch:
            raise ValueError("cache key platform_arch does not match cache storage")
        return self._storage / f"{key.digest}.json"

    def get(self, key: CacheKey) -> dict[str, Any] | None:
        """Return a validated payload, or None only when its entry is absent."""
        path = self._path(key)
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise CacheCorruptError(f"cannot read cache entry {path}: {error}") from error
        try:
            entry = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise CacheCorruptError(f"cache entry is not valid JSON: {path}") from error
        _validate_entry(entry, key)
        return dict(entry["payload"])

    def put(self, key: CacheKey, payload: dict[str, Any]) -> None:
        """Atomically write a checksummed cache payload."""
        path = self._path(key)
        if not isinstance(payload, dict):
            raise TypeError("payload must be a dict")
        payload_bytes = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        entry = {
            "schema_version": _CACHE_SCHEMA_VERSION,
            "key_digest": key.digest,
            "key_fields": key.fields,
            "payload": payload,
            "payload_sha256": hashlib.sha256(payload_bytes).hexdigest(),
        }
        encoded = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
        self._storage.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=self._storage, prefix=f".{key.digest}.", suffix=".tmp", delete=False
            ) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(encoded)
                temporary.flush()
                os.fsync(temporary.fileno())
            assert temporary_path is not None
            os.replace(temporary_path, path)
            directory_fd = os.open(self._storage, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as error:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise OSError(f"cannot write cache entry {path}: {error}") from error


def _validate_entry(entry: Any, key: CacheKey) -> None:
    if not isinstance(entry, dict):
        raise CacheCorruptError("cache entry must be a JSON object")
    expected = {"schema_version", "key_digest", "key_fields", "payload", "payload_sha256"}
    if set(entry) != expected:
        raise CacheCorruptError("cache entry has missing or unexpected fields")
    if entry["schema_version"] != _CACHE_SCHEMA_VERSION:
        raise CacheCorruptError("unsupported cache schema version")
    key_fields = entry["key_fields"]
    if not isinstance(key_fields, dict):
        raise CacheCorruptError("cache key fields must be an object")
    try:
        _validate_key_fields(key_fields)
    except (TypeError, ValueError) as error:
        raise CacheCorruptError(f"invalid cache key fields: {error}") from error
    if key_fields != key.fields or entry["key_digest"] != key.digest:
        raise CacheCorruptError("cache entry key does not match requested key")
    payload = entry["payload"]
    if not isinstance(payload, dict):
        raise CacheCorruptError("cache payload must be an object")
    required_payload_fields = {
        "energy",
        "vina_result_remark",
        "docked_pdbqt",
        "docked_sdf",
        "runtime_sec",
    }
    if not required_payload_fields.issubset(payload):
        raise CacheCorruptError("cache payload is missing required docking result fields")
    energy = payload["energy"]
    runtime_sec = payload["runtime_sec"]
    if isinstance(energy, bool) or not isinstance(energy, (int, float)) or not math.isfinite(energy):
        raise CacheCorruptError("cache docking energy must be finite and numeric")
    if (
        isinstance(runtime_sec, bool)
        or not isinstance(runtime_sec, (int, float))
        or not math.isfinite(runtime_sec)
        or runtime_sec < 0
    ):
        raise CacheCorruptError("cache runtime_sec must be finite and non-negative")
    for field in ("vina_result_remark", "docked_pdbqt", "docked_sdf"):
        if not isinstance(payload[field], str) or not payload[field].strip():
            raise CacheCorruptError(f"cache field {field} must be a non-empty string")
    checksum = entry["payload_sha256"]
    if not isinstance(checksum, str) or _SHA256.fullmatch(checksum) is None:
        raise CacheCorruptError("cache payload checksum is invalid")
    payload_bytes = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )
    if hashlib.sha256(payload_bytes).hexdigest() != checksum:
        raise CacheCorruptError("cache payload checksum mismatch")


__all__ = ["CacheCorruptError", "CacheKey", "ContentAddressedCache"]
