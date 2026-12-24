from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from dockseal.cache import CacheCorruptError, CacheKey, ContentAddressedCache

HASH = "a" * 64
BASE_FIELDS = {
    "receptor_hash": HASH,
    "ligand_pdbqt_hash": "b" * 64,
    "box_hash": "c" * 64,
    "vina_version": "1.2.7",
    "seed": 42,
    "cpu_threads": 1,
    "platform_arch": "linux/amd64",
}


def make_key(**changes: object) -> CacheKey:
    fields = {**BASE_FIELDS, **changes}
    return CacheKey.create(**fields)


def valid_payload(energy: float = -8.1) -> dict[str, Any]:
    return {
        "energy": energy,
        "vina_result_remark": f"REMARK VINA RESULT: {energy:.3f} 0.000 0.000",
        "docked_pdbqt": "ATOM      1 C   LIG A   1       0.000   0.000   0.000  0.00  0.00",
        "docked_sdf": "DockSeal cache test\n$$$$\n",
        "runtime_sec": 0.25,
    }


def test_each_key_component_changes_digest() -> None:
    baseline = make_key()
    variations = {
        "receptor_hash": "d" * 64,
        "ligand_pdbqt_hash": "d" * 64,
        "box_hash": "d" * 64,
        "vina_version": "1.2.8",
        "seed": 43,
        "cpu_threads": 2,
        "platform_arch": "linux/arm64",
    }
    assert all(
        make_key(**{field: value}).digest != baseline.digest
        for field, value in variations.items()
    )


def test_key_fields_are_canonical_and_copied() -> None:
    key = make_key()
    fields = key.fields
    fields["seed"] = 99
    assert key.fields["seed"] == 42
    assert list(key.fields) == [
        "receptor_hash",
        "ligand_pdbqt_hash",
        "box_hash",
        "vina_version",
        "seed",
        "cpu_threads",
        "platform_arch",
    ]


def test_cross_architecture_entries_are_isolated(tmp_path: Path) -> None:
    amd_cache = ContentAddressedCache(tmp_path, "linux/amd64")
    arm_cache = ContentAddressedCache(tmp_path, "linux/arm64")
    amd_key = make_key()
    arm_key = make_key(platform_arch="linux/arm64")
    amd_cache.put(amd_key, valid_payload(-8.1))
    arm_cache.put(arm_key, valid_payload(-8.2))
    assert amd_cache.get(amd_key) == valid_payload(-8.1)
    assert arm_cache.get(arm_key) == valid_payload(-8.2)
    assert (tmp_path / "linux/amd64").is_dir()
    assert (tmp_path / "linux/arm64").is_dir()


def test_miss_and_hit_roundtrip(tmp_path: Path) -> None:
    cache = ContentAddressedCache(tmp_path, "linux/amd64")
    key = make_key()
    payload = valid_payload(-7.5)
    assert cache.get(key) is None
    cache.put(key, payload)
    assert cache.get(key) == payload


def _entry_path(cache: ContentAddressedCache, key: CacheKey) -> Path:
    return cache.root / cache.platform_arch / "entries" / f"{key.digest}.json"


def test_tampered_checksum_raises_cache_corrupt(tmp_path: Path) -> None:
    cache = ContentAddressedCache(tmp_path, "linux/amd64")
    key = make_key()
    cache.put(key, valid_payload())
    entry = json.loads(_entry_path(cache, key).read_text(encoding="utf-8"))
    entry["payload_sha256"] = hashlib.sha256(b"tampered").hexdigest()
    _entry_path(cache, key).write_text(json.dumps(entry), encoding="utf-8")
    with pytest.raises(CacheCorruptError):
        cache.get(key)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda entry: entry.pop("payload"),
        lambda entry: entry.update(schema_version=999),
        lambda entry: entry.update(key_digest="0" * 64),
        lambda entry: entry.update(payload=[]),
        lambda entry: entry.update(payload_sha256="not-a-hash"),
        lambda entry: entry.update(key_fields={"wrong": True}),
    ],
)
def test_malformed_entries_raise_cache_corrupt(tmp_path: Path, mutation: object) -> None:
    cache = ContentAddressedCache(tmp_path, "linux/amd64")
    key = make_key()
    cache.put(key, valid_payload())
    entry = json.loads(_entry_path(cache, key).read_text(encoding="utf-8"))
    mutation(entry)
    _entry_path(cache, key).write_text(json.dumps(entry), encoding="utf-8")
    with pytest.raises(CacheCorruptError):
        cache.get(key)


def test_payload_missing_result_fields_raises_cache_corrupt(tmp_path: Path) -> None:
    cache = ContentAddressedCache(tmp_path, "linux/amd64")
    key = make_key()
    cache.put(key, {"energy": -8.0})
    with pytest.raises(CacheCorruptError, match="missing required"):
        cache.get(key)


def test_invalid_json_raises_cache_corrupt(tmp_path: Path) -> None:
    cache = ContentAddressedCache(tmp_path, "linux/amd64")
    key = make_key()
    path = _entry_path(cache, key)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(CacheCorruptError):
        cache.get(key)


def test_put_is_atomic_friendly_and_leaves_no_temp_file(tmp_path: Path) -> None:
    cache = ContentAddressedCache(tmp_path, "linux/amd64")
    key = make_key()
    cache.put(key, valid_payload())
    entries = list((tmp_path / "linux/amd64" / "entries").iterdir())
    assert [path.suffix for path in entries] == [".json"]


def test_invalid_key_component_is_rejected() -> None:
    with pytest.raises(ValueError):
        make_key(receptor_hash="not-a-sha256")
    with pytest.raises(ValueError):
        make_key(cpu_threads=0)
