"""DockSeal command-line entry point."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from dockseal.cache import CacheCorruptError
from dockseal.exit_codes import ProcessExitCode
from dockseal.manifest import (
    EnvironmentMismatchError,
    ManifestValidationError,
    verify_lockfile_versions,
)
from dockseal.packs import authorize_pack, build_run_config, load_pack, verify_pack_input_files
from dockseal.security import ConfigurationError, SecurityDeniedError, authorize_target
from dockseal.verification import RunVerificationError, verify_run_artifacts


class ExitCodeArgumentParser(argparse.ArgumentParser):
    """Map command-line syntax errors to DockSeal's config-invalid code."""

    def error(self, message: str) -> None:
        self.exit(int(ProcessExitCode.CONFIG_INVALID), f"error: {message}\n")


def load_config(config_path: Path) -> dict[str, Any]:
    try:
        content = config_path.read_text(encoding="utf-8")
        config = json.loads(content) if config_path.suffix.lower() == ".json" else yaml.safe_load(content)
    except (OSError, json.JSONDecodeError, yaml.YAMLError) as error:
        raise ConfigurationError(f"Cannot read configuration: {error}") from error
    if not isinstance(config, dict):
        raise ConfigurationError("Configuration root must be an object")
    target_id = config.get("target_id")
    if not isinstance(target_id, str) or not target_id.strip():
        raise ConfigurationError("Configuration must define a non-empty target_id")
    return config


def parse_target_id(config_path: Path) -> str:
    return load_config(config_path)["target_id"]


def run_preflight(
    config_path: Path,
    output: Path | None = None,
    cpu: int = 1,
    workers: int = 1,
    resume: bool = False,
    allowlist: Path | None = None,
) -> int:
    config = load_config(config_path)
    target = authorize_target(config["target_id"], allowlist)
    if output is None:
        raise ConfigurationError("--out is required for an authorized run")
    if cpu < 1:
        raise ConfigurationError("--cpu must be a positive integer")
    if workers < 1:
        raise ConfigurationError("--workers must be a positive integer")
    from dockseal.pipeline import run_pipeline
    return run_pipeline(config, target, output, cpu, workers=workers, resume=resume)


def run_pack_preflight(
    pack_dir: Path,
    output: Path | None = None,
    cpu: int = 1,
    workers: int = 1,
    resume: bool = False,
    allowlist: Path | None = None,
) -> int:
    if output is None:
        raise ConfigurationError("--out is required for an authorized run")
    if cpu < 1:
        raise ConfigurationError("--cpu must be a positive integer")
    if workers < 1:
        raise ConfigurationError("--workers must be a positive integer")
    bundle = load_pack(pack_dir)
    target = authorize_pack(bundle, allowlist)
    config = build_run_config(bundle)
    verify_pack_input_files(bundle, config)
    from dockseal.pipeline import run_pipeline

    return run_pipeline(config, target, output, cpu, workers=workers, resume=resume)


def verify_run_directory(run_dir: Path) -> int:
    from dockseal.environment import verify_locked_environment

    manifest = verify_run_artifacts(run_dir)
    expected = manifest.get("environment", {}).get("installed_versions")
    if not isinstance(expected, dict):
        raise ManifestValidationError("Manifest does not record installed_versions")
    actual = verify_locked_environment(Path(__file__).resolve().parents[2])
    verify_lockfile_versions(expected, actual)
    print(f"Run artifacts and locked environment verified: {run_dir}")
    return int(ProcessExitCode.OK)


def build_parser() -> argparse.ArgumentParser:
    parser = ExitCodeArgumentParser(prog="dockseal", description="Reproducible benchmark pipeline")
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run", help="authorize and run a benchmark configuration")
    run_input = run_parser.add_mutually_exclusive_group(required=True)
    run_input.add_argument("--config", type=Path)
    run_input.add_argument("--pack", type=Path, help="directory containing a validated target pack")
    run_parser.add_argument("--out", type=Path)
    run_parser.add_argument("--cpu", type=int, default=1)
    run_parser.add_argument("--workers", type=int, default=1)
    run_parser.add_argument("--resume", action="store_true")
    run_parser.add_argument("--allowlist", type=Path, help="explicit target allowlist JSON path")
    pack_parser = subparsers.add_parser("pack", help="inspect a target pack")
    pack_subparsers = pack_parser.add_subparsers(dest="pack_command", required=True)
    pack_validate_parser = pack_subparsers.add_parser(
        "validate", help="check pack schema and hashes without granting execution approval"
    )
    pack_validate_parser.add_argument("pack_dir", type=Path)
    verify_parser = subparsers.add_parser("verify", help="validate a run manifest and artifacts")
    verify_parser.add_argument("--run-dir", required=True, type=Path)
    export_parser = subparsers.add_parser("export-csv", help="export verified run summaries as CSV and RESULT.md")
    export_parser.add_argument("--run-dir", required=True, type=Path)
    export_parser.add_argument("--out", type=Path, help="separate output directory outside the run directory")
    export_parser.add_argument("--no-bom", action="store_true", help="write UTF-8 CSV without a BOM")
    repro_parser = subparsers.add_parser("verify-repro", help="compare two completed run directories")
    repro_parser.add_argument("--ref", required=True, type=Path)
    repro_parser.add_argument("--cand", required=True, type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            if args.pack is not None:
                return run_pack_preflight(
                    args.pack, args.out, args.cpu, args.workers, args.resume, args.allowlist
                )
            return run_preflight(args.config, args.out, args.cpu, args.workers, args.resume, args.allowlist)
        if args.command == "pack" and args.pack_command == "validate":
            bundle = load_pack(args.pack_dir)
            print(
                f"Pack {bundle.pins['target_id']} passes schema and hash checks; "
                "execution approval is not established."
            )
            return int(ProcessExitCode.OK)
        if args.command == "verify":
            return verify_run_directory(args.run_dir)
        if args.command == "export-csv":
            from dockseal.exporter import export_run

            return export_run(args.run_dir, args.out, no_bom=args.no_bom, verify=verify_run_directory)
        from dockseal.repro import compare_runs
        summary = compare_runs(args.ref, args.cand)
        print(json.dumps(summary, sort_keys=True, indent=2))
        return int(ProcessExitCode.OK if summary["passed"] else ProcessExitCode.CONFIG_INVALID)
    except SecurityDeniedError as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.SECURITY_DENIED)
    except EnvironmentMismatchError as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.ENVIRONMENT_MISMATCH)
    except CacheCorruptError as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.CACHE_CORRUPT)
    except sqlite3.Error as error:
        print(f"SQLite operation failed: {error}", file=sys.stderr)
        return int(ProcessExitCode.CONFIG_INVALID)
    except (ConfigurationError, ManifestValidationError, RunVerificationError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.CONFIG_INVALID)


if __name__ == "__main__":
    raise SystemExit(main())
