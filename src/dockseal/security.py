"""Default-deny target authorization for public academic benchmarks."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from dockseal.exit_codes import ProcessExitCode


def default_allowlist_path() -> Path:
    source_path = Path(__file__).resolve().parents[2] / "allowlist.json"
    if source_path.is_file():
        return source_path
    return Path.cwd() / "allowlist.json"


DEFAULT_ALLOWLIST = default_allowlist_path()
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


def load_allowlist(path: Path = DEFAULT_ALLOWLIST) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise SecurityDeniedError("Target allowlist is missing; default-deny applies") from error
    except OSError as error:
        raise ConfigurationError(f"Cannot read target allowlist: {path}") from error
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ConfigurationError(f"Target allowlist is not valid JSON: {path}") from error

    if not isinstance(data, dict) or not isinstance(data.get("targets"), list):
        raise ConfigurationError("Target allowlist must contain a targets array")
    if not isinstance(data.get("allowlist_id"), str) or not data["allowlist_id"].strip():
        raise ConfigurationError("Target allowlist must contain a non-empty allowlist_id")
    for index, target in enumerate(data["targets"]):
        if not isinstance(target, dict) or not isinstance(target.get("target_id"), str):
            raise ConfigurationError(f"Allowlist target at index {index} must have a target_id")
    return data


def authorize_target(
    target_id: str,
    allowlist: dict[str, Any] | Path = DEFAULT_ALLOWLIST,
) -> dict[str, Any]:
    if not isinstance(target_id, str) or not target_id.strip():
        raise ConfigurationError("target_id must be a non-empty string")
    if contains_restricted_term(target_id):
        raise SecurityDeniedError("Target identifier matches a restricted-use keyword")

    entries = load_allowlist(allowlist) if isinstance(allowlist, Path) else allowlist
    if not isinstance(entries, dict) or not isinstance(entries.get("targets"), list):
        raise ConfigurationError("Target allowlist must contain a targets array")

    for entry in entries["targets"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("target_id"), str):
            raise ConfigurationError("Every allowlist entry must contain a target_id")
        searchable = " ".join(
            str(entry.get(field, "")) for field in ("target_id", "pdb_id", "description", "keywords")
        )
        if contains_restricted_term(searchable):
            raise SecurityDeniedError("Allowlist entry contains a restricted-use keyword")
        if entry["target_id"].casefold() == target_id.casefold():
            return entry

    raise SecurityDeniedError(f"Target {target_id!r} is not explicitly allowlisted")
