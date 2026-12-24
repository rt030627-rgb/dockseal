#!/usr/bin/env python3
"""Verify and snapshot DockSeal cache entries for cache-only Colab recovery."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from dockseal.cache import CacheCorruptError, CacheKey, ContentAddressedCache
from dockseal.exit_codes import ProcessExitCode
from dockseal.generation import copy_sqlite_database, resolve_generation_dir
from dockseal.manifest import environment_info
from dockseal.verification import RunVerificationError, verify_run_artifacts

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_PLATFORM_ARCH = re.compile(r"[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*\Z")
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
_SNAPSHOT_NAME = re.compile(r"snap-[0-9]{20}-[0-9a-f]{8}\Z")
_TEMP_CACHE_NAME = re.compile(r"\.[0-9a-f]{64}\.[A-Za-z0-9_-]+\.tmp\Z")
_SNAPSHOT_SCHEMA_VERSION = 1
_ARCHIVE_SCHEMA_VERSION = 1


class SnapshotError(RuntimeError):
    """A cache snapshot or result archive is invalid or cannot be restored."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _canonical_json_bytes(value: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode("utf-8")
        + b"\n"
    )


def _fsync_file(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _validate_id(value: str, field: str) -> None:
    if not isinstance(value, str) or _SAFE_ID.fullmatch(value) is None:
        raise SnapshotError(f"{field} contains unsupported path characters")


def _validate_arch(value: str) -> None:
    if not isinstance(value, str) or _PLATFORM_ARCH.fullmatch(value) is None:
        raise SnapshotError("platform_arch must have the form platform/architecture")


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _require_separate_trees(source: Path, destination: Path) -> None:
    source_path = source.resolve()
    destination_path = destination.resolve()
    if (
        source_path == destination_path
        or _is_relative_to(source_path, destination_path)
        or _is_relative_to(destination_path, source_path)
    ):
        raise SnapshotError("Local cache and Drive snapshot paths must be separate trees")


def _directory_tree(
    root: Path,
    parts: tuple[str, ...],
    *,
    create: bool,
    error_type: type[Exception],
) -> Path | None:
    if root.is_symlink():
        raise error_type(f"Directory root may not be a symlink: {root}")
    if not root.exists():
        if not create:
            return None
        root.mkdir(parents=True, exist_ok=True)
    if not root.is_dir():
        raise error_type(f"Directory root is not a regular directory: {root}")

    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise error_type(f"Directory path may not contain symlinks: {current}")
        if not current.exists():
            if not create:
                return None
            current.mkdir()
        if not current.is_dir():
            raise error_type(f"Directory path is not a regular directory: {current}")
    return current


def _file_under(root: Path, parts: tuple[str, ...], *, error_type: type[Exception]) -> Path:
    parent = _directory_tree(root, parts[:-1], create=False, error_type=error_type)
    if parent is None:
        raise error_type(f"File parent directory is missing under {root}")
    path = parent / parts[-1]
    if path.is_symlink() or not path.is_file():
        raise error_type(f"Expected a regular file under {root}: {path.name}")
    return path


def _validate_regular_tree(root: Path, description: str) -> None:
    if root.is_symlink() or not root.is_dir():
        raise SnapshotError(f"{description} must be a regular directory")
    for path in root.rglob("*"):
        if path.is_symlink() or (not path.is_dir() and not path.is_file()):
            raise SnapshotError(
                f"{description} may contain only regular files and directories: {path.name}"
            )


def _cache_entry_paths(cache_root: Path, platform_arch: str) -> list[Path]:
    _validate_arch(platform_arch)
    if cache_root.is_symlink():
        raise CacheCorruptError(f"Cache root may not be a symlink: {cache_root}")
    if not cache_root.exists():
        return []
    if not cache_root.is_dir():
        raise CacheCorruptError(f"Cache root is not a regular directory: {cache_root}")
    checked_arch_root = _directory_tree(
        cache_root,
        tuple(platform_arch.split("/")),
        create=False,
        error_type=CacheCorruptError,
    )
    if checked_arch_root is None:
        return []
    checked_entries_dir = _directory_tree(
        cache_root,
        (*platform_arch.split("/"), "entries"),
        create=False,
        error_type=CacheCorruptError,
    )
    if checked_entries_dir is None:
        return []

    cache = ContentAddressedCache(cache_root, platform_arch)
    result: list[Path] = []
    for path in sorted(checked_entries_dir.iterdir()):
        if path.is_symlink():
            raise CacheCorruptError(f"Cache entry may not be a symlink: {path.name}")
        if path.is_file() and _TEMP_CACHE_NAME.fullmatch(path.name):
            continue
        if not path.is_file() or path.suffix != ".json":
            raise CacheCorruptError(f"Unexpected item in cache entries: {path.name}")
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise CacheCorruptError(f"Cache entry is not readable JSON: {path.name}") from error
        if not isinstance(entry, dict) or not isinstance(entry.get("key_fields"), dict):
            raise CacheCorruptError(f"Cache entry key fields are invalid: {path.name}")
        try:
            key = CacheKey.create(**entry["key_fields"])
        except (TypeError, ValueError) as error:
            raise CacheCorruptError(f"Cache entry key is invalid: {path.name}") from error
        if key.fields["platform_arch"] != platform_arch:
            raise CacheCorruptError(
                f"Cache entry architecture differs from its directory: {path.name}"
            )
        if path.name != f"{key.digest}.json":
            raise CacheCorruptError(
                f"Cache filename does not match its content address: {path.name}"
            )
        payload = cache.get(key)
        if payload is None:
            raise CacheCorruptError(f"Cache entry disappeared during validation: {path.name}")
        result.append(path)
    return result


def _copy_file_atomic(source: Path, destination: Path, expected_sha256: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if destination.is_symlink() or not destination.is_file():
            raise CacheCorruptError(
                f"Snapshot cache destination is not a regular file: {destination}"
            )
        if _sha256_file(destination) != expected_sha256:
            raise CacheCorruptError(
                f"Existing content-addressed snapshot differs: {destination.name}"
            )
        return

    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
    try:
        with source.open("rb") as src, temporary.open("xb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        if _sha256_file(temporary) != expected_sha256:
            raise CacheCorruptError(f"Copied cache entry hash mismatch: {source.name}")
        os.replace(temporary, destination)
        _fsync_directory(destination.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _read_snapshot(
    snapshot_dir: Path, snapshot_root: Path
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if snapshot_dir.is_symlink() or not snapshot_dir.is_dir():
        raise SnapshotError(f"Snapshot path is not a regular directory: {snapshot_dir.name}")
    ready = snapshot_dir / "READY"
    manifest_path = snapshot_dir / "snapshot.json"
    if ready.is_symlink() or manifest_path.is_symlink():
        raise CacheCorruptError("Snapshot marker and manifest may not be symlinks")
    try:
        raw = manifest_path.read_bytes()
        marker = ready.read_text(encoding="ascii")
        manifest = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CacheCorruptError(f"Snapshot manifest is unreadable: {snapshot_dir.name}") from error
    if not isinstance(manifest, dict):
        raise SnapshotError("Snapshot manifest root must be an object")
    if marker != hashlib.sha256(raw).hexdigest() + "\n":
        raise CacheCorruptError(f"Snapshot READY digest mismatch: {snapshot_dir.name}")
    required = {
        "schema_version",
        "target_id",
        "run_id",
        "platform_arch",
        "created_at_utc",
        "cache_entry_count",
        "files",
    }
    if set(manifest) != required or manifest["schema_version"] != _SNAPSHOT_SCHEMA_VERSION:
        raise SnapshotError(f"Unsupported snapshot schema: {snapshot_dir.name}")
    _validate_id(manifest["target_id"], "target_id")
    _validate_id(manifest["run_id"], "run_id")
    _validate_arch(manifest["platform_arch"])
    files = manifest["files"]
    if not isinstance(files, list) or type(manifest["cache_entry_count"]) is not int:
        raise SnapshotError("Snapshot file list or cache entry count is invalid")
    if manifest["cache_entry_count"] != len(files):
        raise CacheCorruptError("Snapshot cache entry count does not match its manifest")

    expected_prefix = f"cache/{manifest['platform_arch']}/entries/"
    seen: set[str] = set()
    for item in files:
        if not isinstance(item, dict) or set(item) != {"path", "sha256", "size_bytes"}:
            raise SnapshotError("Snapshot file record is malformed")
        relative = item["path"]
        digest = item["sha256"]
        size_bytes = item["size_bytes"]
        if (
            not isinstance(relative, str)
            or not relative.startswith(expected_prefix)
            or not isinstance(digest, str)
            or _SHA256.fullmatch(digest) is None
            or type(size_bytes) is not int
            or size_bytes < 0
        ):
            raise SnapshotError("Snapshot file path, digest, or size is invalid")
        posix_path = PurePosixPath(relative)
        if (
            posix_path.is_absolute()
            or ".." in posix_path.parts
            or posix_path.as_posix() != relative
            or relative in seen
        ):
            raise SnapshotError("Snapshot contains an unsafe or duplicate file path")
        name = posix_path.name
        if re.fullmatch(r"[0-9a-f]{64}\.json", name) is None:
            raise SnapshotError("Snapshot cache filename is not content addressed")
        seen.add(relative)
        source = _file_under(snapshot_root, posix_path.parts, error_type=CacheCorruptError)
        if source.stat().st_size != size_bytes or _sha256_file(source) != digest:
            raise CacheCorruptError(f"Snapshot cache entry SHA-256 mismatch: {name}")
    return manifest, files


def snapshot_cache(
    cache_root: Path,
    snapshot_root: Path,
    *,
    target_id: str,
    run_id: str,
    platform_arch: str | None = None,
) -> Path:
    """Validate local cache entries and publish a Drive snapshot with READY last."""
    _validate_id(target_id, "target_id")
    _validate_id(run_id, "run_id")
    arch = platform_arch or environment_info()["platform_arch"]
    _validate_arch(arch)
    _require_separate_trees(cache_root, snapshot_root)
    if snapshot_root.exists() and (snapshot_root.is_symlink() or not snapshot_root.is_dir()):
        raise SnapshotError("Snapshot root must be a regular directory")

    local_entries = _cache_entry_paths(cache_root, arch)
    _directory_tree(snapshot_root, (), create=True, error_type=SnapshotError)
    cache_store = snapshot_root / "cache"
    _directory_tree(
        snapshot_root,
        ("cache", *arch.split("/"), "entries"),
        create=True,
        error_type=CacheCorruptError,
    )
    file_records: list[dict[str, Any]] = []
    for source in local_entries:
        relative = PurePosixPath("cache", *arch.split("/"), "entries", source.name)
        destination = snapshot_root.joinpath(*relative.parts)
        _directory_tree(
            snapshot_root,
            relative.parts[:-1],
            create=True,
            error_type=CacheCorruptError,
        )
        digest = _sha256_file(source)
        _copy_file_atomic(source, destination, digest)
        record = {
            "path": relative.as_posix(),
            "sha256": digest,
            "size_bytes": source.stat().st_size,
        }
        file_records.append(record)

    # Revalidate Drive copies through the same content-addressed cache reader.
    drive_cache = cache_store
    for record in file_records:
        relative = PurePosixPath(record["path"])
        drive_path = _file_under(snapshot_root, relative.parts, error_type=CacheCorruptError)
        try:
            entry = json.loads(drive_path.read_text(encoding="utf-8"))
            key = CacheKey.create(**entry["key_fields"])
        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            raise CacheCorruptError(
                f"Copied cache entry cannot be validated: {drive_path.name}"
            ) from error
        if ContentAddressedCache(drive_cache, arch).get(key) is None:
            raise CacheCorruptError(f"Copied cache entry failed validation: {drive_path.name}")

    snapshot_id = f"snap-{time.time_ns():020d}-{uuid.uuid4().hex[:8]}"
    snapshots_dir = _directory_tree(
        snapshot_root, ("snapshots",), create=True, error_type=SnapshotError
    )
    assert snapshots_dir is not None
    snapshot_dir = snapshots_dir / snapshot_id
    snapshot_dir.mkdir()
    manifest = {
        "schema_version": _SNAPSHOT_SCHEMA_VERSION,
        "target_id": target_id,
        "run_id": run_id,
        "platform_arch": arch,
        "created_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "cache_entry_count": len(file_records),
        "files": file_records,
    }
    manifest_bytes = _canonical_json_bytes(manifest)
    manifest_path = snapshot_dir / "snapshot.json"
    manifest_path.write_bytes(manifest_bytes)
    _fsync_file(manifest_path)
    ready_temp = snapshot_dir / ".READY.tmp"
    ready_temp.write_text(hashlib.sha256(manifest_bytes).hexdigest() + "\n", encoding="ascii")
    _fsync_file(ready_temp)
    os.replace(ready_temp, snapshot_dir / "READY")
    _fsync_directory(snapshot_dir)
    _fsync_directory(snapshots_dir)
    return snapshot_dir


def restore_latest_cache(
    snapshot_root: Path,
    output_dir: Path,
    *,
    target_id: str,
    run_id: str,
    platform_arch: str | None = None,
) -> tuple[Path, str] | None:
    """Restore only a verified cache snapshot into a new local output directory."""
    _validate_id(target_id, "target_id")
    _validate_id(run_id, "run_id")
    arch = platform_arch or environment_info()["platform_arch"]
    _validate_arch(arch)
    _require_separate_trees(output_dir, snapshot_root)
    if output_dir.exists():
        raise SnapshotError(f"Refusing to replace an existing local output directory: {output_dir}")
    if snapshot_root.is_symlink():
        raise SnapshotError("Snapshot root may not be a symlink")
    if not snapshot_root.exists():
        return None
    snapshots_dir = _directory_tree(
        snapshot_root, ("snapshots",), create=False, error_type=CacheCorruptError
    )
    if snapshots_dir is None:
        return None
    candidates = sorted(
        (
            path
            for path in snapshots_dir.iterdir()
            if _SNAPSHOT_NAME.fullmatch(path.name)
            and not path.is_symlink()
            and (path / "READY").is_file()
        ),
        key=lambda path: path.name,
        reverse=True,
    )
    if not candidates:
        return None

    snapshot_dir = candidates[0]
    manifest, files = _read_snapshot(snapshot_dir, snapshot_root)
    if manifest["target_id"] != target_id or manifest["run_id"] != run_id:
        raise SnapshotError(
            "Latest cache snapshot target or run ID does not match the selected pack"
        )
    if manifest["platform_arch"] != arch:
        raise SnapshotError(
            f"Cache snapshot architecture {manifest['platform_arch']} differs from runtime {arch}; "
            "cache entries are not shared across architectures"
        )

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    stage = output_dir.with_name(f".{output_dir.name}.restore-{uuid.uuid4().hex}.tmp")
    if stage.exists() or stage.is_symlink():
        raise SnapshotError(f"Local restore staging path already exists: {stage}")
    stage.mkdir()
    try:
        local_cache = stage / ".dockseal_cache"
        for record in files:
            relative = PurePosixPath(record["path"])
            drive_path = _file_under(snapshot_root, relative.parts, error_type=CacheCorruptError)
            entry_name = relative.name
            local_path = local_cache.joinpath(*arch.split("/"), "entries", entry_name)
            _copy_file_atomic(drive_path, local_path, record["sha256"])
        restored_entries = _cache_entry_paths(local_cache, arch)
        if len(restored_entries) != manifest["cache_entry_count"]:
            raise CacheCorruptError("Restored cache entry count differs from the verified snapshot")
        os.replace(stage, output_dir)
        _fsync_directory(output_dir.parent)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return output_dir / ".dockseal_cache", snapshot_dir.name


def archive_verified_results(
    run_dir: Path,
    export_dir: Path,
    archive_root: Path,
    *,
    target_id: str,
    run_id: str,
) -> Path:
    """Copy a verified completed generation and CSV export to Drive without running SQLite there."""
    _validate_id(target_id, "target_id")
    _validate_id(run_id, "run_id")
    _require_separate_trees(run_dir, archive_root)
    if archive_root.exists() and (archive_root.is_symlink() or not archive_root.is_dir()):
        raise SnapshotError("Archive root must be a regular directory")
    if export_dir.is_symlink():
        raise SnapshotError("Export directory may not be a symlink")
    _require_separate_trees(run_dir, export_dir)
    _require_separate_trees(export_dir, archive_root)
    manifest = verify_run_artifacts(run_dir)
    if (
        manifest.get("security_gate", {}).get("target_id") != target_id
        or manifest.get("run_id") != run_id
    ):
        raise SnapshotError("Verified run target or run ID does not match the selected pack")
    generation = resolve_generation_dir(run_dir)
    export_dir = export_dir.resolve(strict=True)
    if not export_dir.is_dir() or _is_relative_to(export_dir, run_dir.resolve()):
        raise SnapshotError("Export directory must be a separate local directory")
    _validate_regular_tree(export_dir, "Export directory")
    _validate_regular_tree(generation, "Completed generation")
    required_exports = {
        "RESULT.md",
        "ranking_summary.csv",
        "metrics_overview.csv",
        "error_breakdown.csv",
    }
    present_exports = {
        path.name for path in export_dir.iterdir() if path.is_file() and not path.is_symlink()
    }
    if not required_exports.issubset(present_exports):
        raise SnapshotError("Verified export directory is missing one or more required files")

    _directory_tree(archive_root, (), create=True, error_type=SnapshotError)
    archive_id = f"archive-{time.time_ns():020d}-{uuid.uuid4().hex[:8]}"
    archive_dir = archive_root / archive_id
    archive_dir.mkdir()
    local_stage = Path(tempfile.mkdtemp(prefix="dockseal-verified-archive-"))
    local_run = local_stage / "run"
    local_export = local_stage / "export"
    try:

        def ignore_live_sqlite(_directory: str, names: list[str]) -> set[str]:
            return {
                name
                for name in names
                if name in {"results.sqlite", "results.sqlite-wal", "results.sqlite-shm"}
            }

        shutil.copytree(generation, local_run, ignore=ignore_live_sqlite)
        if not copy_sqlite_database(generation / "results.sqlite", local_run / "results.sqlite"):
            raise SnapshotError("Verified run is missing results.sqlite")
        shutil.copytree(export_dir, local_export)
        staged_manifest = verify_run_artifacts(local_run)
        if staged_manifest.get("run_id") != run_id:
            raise SnapshotError("Staged archive run ID changed during local copy")

        file_records: list[dict[str, Any]] = []
        for source_root, relative_root in ((local_run, "run"), (local_export, "export")):
            for source in sorted(source_root.rglob("*")):
                if source.is_symlink():
                    raise SnapshotError(f"Result archive may not contain symlinks: {source.name}")
                if not source.is_file():
                    continue
                relative = PurePosixPath(relative_root, source.relative_to(source_root).as_posix())
                destination = archive_dir.joinpath(*relative.parts)
                digest = _sha256_file(source)
                _copy_file_atomic(source, destination, digest)
                file_records.append(
                    {
                        "path": relative.as_posix(),
                        "sha256": digest,
                        "size_bytes": source.stat().st_size,
                    }
                )

        archive_manifest = {
            "schema_version": _ARCHIVE_SCHEMA_VERSION,
            "target_id": target_id,
            "run_id": run_id,
            "created_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "files": file_records,
        }
        archive_bytes = _canonical_json_bytes(archive_manifest)
        archive_manifest_path = archive_dir / "archive.json"
        archive_manifest_path.write_bytes(archive_bytes)
        _fsync_file(archive_manifest_path)
        for record in file_records:
            path = archive_dir.joinpath(*PurePosixPath(record["path"]).parts)
            if (
                path.stat().st_size != record["size_bytes"]
                or _sha256_file(path) != record["sha256"]
            ):
                raise CacheCorruptError(f"Drive result archive SHA-256 mismatch: {path.name}")
        ready_tmp = archive_dir / ".READY.tmp"
        ready_tmp.write_text(hashlib.sha256(archive_bytes).hexdigest() + "\n", encoding="ascii")
        _fsync_file(ready_tmp)
        os.replace(ready_tmp, archive_dir / "READY")
        _fsync_directory(archive_dir)
        _fsync_directory(archive_root)
    except Exception:
        shutil.rmtree(archive_dir, ignore_errors=False)
        raise
    finally:
        shutil.rmtree(local_stage)
    return archive_dir


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    platform_parser = commands.add_parser(
        "platform", help="print DockSeal's normalized platform_arch"
    )
    platform_parser.set_defaults(action="platform")

    snapshot_parser = commands.add_parser("snapshot", help="validate and snapshot the local cache")
    snapshot_parser.add_argument("--cache-root", type=Path, required=True)
    snapshot_parser.add_argument("--snapshot-root", type=Path, required=True)
    snapshot_parser.add_argument("--target-id", required=True)
    snapshot_parser.add_argument("--run-id", required=True)
    snapshot_parser.add_argument("--platform-arch")
    snapshot_parser.set_defaults(action="snapshot")

    restore_parser = commands.add_parser(
        "restore", help="restore the latest verified cache snapshot locally"
    )
    restore_parser.add_argument("--snapshot-root", type=Path, required=True)
    restore_parser.add_argument("--output-dir", type=Path, required=True)
    restore_parser.add_argument("--target-id", required=True)
    restore_parser.add_argument("--run-id", required=True)
    restore_parser.add_argument("--platform-arch")
    restore_parser.set_defaults(action="restore")

    archive_parser = commands.add_parser(
        "archive-results", help="back up verified completed results"
    )
    archive_parser.add_argument("--run-dir", type=Path, required=True)
    archive_parser.add_argument("--export-dir", type=Path, required=True)
    archive_parser.add_argument("--archive-root", type=Path, required=True)
    archive_parser.add_argument("--target-id", required=True)
    archive_parser.add_argument("--run-id", required=True)
    archive_parser.set_defaults(action="archive-results")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.action == "platform":
            print(environment_info()["platform_arch"])
            return int(ProcessExitCode.OK)
        if args.action == "snapshot":
            snapshot = snapshot_cache(
                args.cache_root,
                args.snapshot_root,
                target_id=args.target_id,
                run_id=args.run_id,
                platform_arch=args.platform_arch,
            )
            print(snapshot)
            return int(ProcessExitCode.OK)
        if args.action == "restore":
            restored = restore_latest_cache(
                args.snapshot_root,
                args.output_dir,
                target_id=args.target_id,
                run_id=args.run_id,
                platform_arch=args.platform_arch,
            )
            if restored is None:
                print("NO_VERIFIED_SNAPSHOT")
                return 4
            cache_root, snapshot_name = restored
            print(
                json.dumps(
                    {"cache_root": str(cache_root), "snapshot": snapshot_name}, sort_keys=True
                )
            )
            return int(ProcessExitCode.OK)
        if args.action == "archive-results":
            archive = archive_verified_results(
                args.run_dir,
                args.export_dir,
                args.archive_root,
                target_id=args.target_id,
                run_id=args.run_id,
            )
            print(archive)
            return int(ProcessExitCode.OK)
        raise SnapshotError(f"Unsupported command: {args.action}")
    except CacheCorruptError as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.CACHE_CORRUPT)
    except (OSError, SnapshotError, RunVerificationError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.CONFIG_INVALID)


if __name__ == "__main__":
    raise SystemExit(main())
