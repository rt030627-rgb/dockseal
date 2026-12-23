"""DockSeal command-line entry point."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dockseal.exit_codes import ProcessExitCode
from dockseal.manifest import EnvironmentMismatchError, ManifestValidationError, validate_manifest
from dockseal.security import ConfigurationError, SecurityDeniedError, authorize_target


class ExitCodeArgumentParser(argparse.ArgumentParser):
    """Map command-line syntax errors to DockSeal's config-invalid code."""

    def error(self, message: str) -> None:
        self.exit(int(ProcessExitCode.CONFIG_INVALID), f"error: {message}\n")


def parse_target_id(config_path: Path) -> str:
    try:
        content = config_path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ConfigurationError(f"Configuration file does not exist: {config_path}") from error
    except OSError as error:
        raise ConfigurationError(f"Cannot read configuration file: {config_path}") from error

    if config_path.suffix.lower() == ".json":
        try:
            config: Any = json.loads(content)
        except json.JSONDecodeError as error:
            raise ConfigurationError(f"Configuration file is not valid JSON: {config_path}") from error
        if not isinstance(config, dict):
            raise ConfigurationError("Configuration root must be an object")
        target_id = config.get("target_id")
    else:
        target_id = None
        for line in content.splitlines():
            match = re.match(r"^\s*target_id\s*:\s*(.*?)\s*(?:#.*)?$", line)
            if match is not None:
                target_id = match.group(1).strip().strip("\"'")
                break

    if not isinstance(target_id, str) or not target_id.strip():
        raise ConfigurationError("Configuration must define a non-empty target_id")
    return target_id


def run_preflight(config_path: Path) -> int:
    target_id = parse_target_id(config_path)
    authorize_target(target_id)
    print("Security gate passed; execution pipeline is not implemented in this stage", file=sys.stderr)
    return int(ProcessExitCode.CONFIG_INVALID)


def verify_run_directory(run_dir: Path) -> int:
    manifest_path = run_dir / "run_manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ConfigurationError(f"Run manifest is missing: {manifest_path}") from error
    except OSError as error:
        raise ConfigurationError(f"Cannot read run manifest: {manifest_path}") from error
    except json.JSONDecodeError as error:
        raise ConfigurationError(f"Run manifest is not valid JSON: {manifest_path}") from error
    if not isinstance(manifest, dict):
        raise ManifestValidationError("Run manifest root must be an object")
    validate_manifest(manifest)
    print(f"Run manifest verified: {manifest_path}")
    return int(ProcessExitCode.OK)


def build_parser() -> argparse.ArgumentParser:
    parser = ExitCodeArgumentParser(prog="dockseal", description="Reproducible benchmark pipeline")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="authorize and run a benchmark configuration")
    run_parser.add_argument("--config", required=True, type=Path)

    verify_parser = subparsers.add_parser("verify", help="validate a run manifest")
    verify_parser.add_argument("--run-dir", required=True, type=Path)

    repro_parser = subparsers.add_parser("verify-repro", help="compare two completed run directories")
    repro_parser.add_argument("--ref", required=True, type=Path)
    repro_parser.add_argument("--cand", required=True, type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return run_preflight(args.config)
        if args.command == "verify":
            return verify_run_directory(args.run_dir)
        print("verify-repro is not implemented in this stage", file=sys.stderr)
        return int(ProcessExitCode.CONFIG_INVALID)
    except SecurityDeniedError as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.SECURITY_DENIED)
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.CONFIG_INVALID)
    except EnvironmentMismatchError as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.ENVIRONMENT_MISMATCH)
    except ManifestValidationError as error:
        print(str(error), file=sys.stderr)
        return int(ProcessExitCode.CONFIG_INVALID)


if __name__ == "__main__":
    raise SystemExit(main())
