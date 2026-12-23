#!/usr/bin/env python3
"""Audit declared runtime dependencies for known core-license restrictions."""

from __future__ import annotations

import hashlib
import importlib.metadata
import re
import sys
import tomllib
from collections import deque
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

PROJECT_FILE = Path(__file__).resolve().parents[1] / "pyproject.toml"
FORBIDDEN = re.compile(
    r"\b(?:AGPL|GPL)(?:[- ]?(?:v?\d+(?:\.\d+)?|only|or-later))?\b"
    r"|\bnon[- ]commercial\b|\bproprietary\b|\bcommercial use prohibited\b",
    re.IGNORECASE,
)
ALLOWED_MARKERS = (
    "mit",
    "isc",
    "bsd",
    "apache-2.0",
    "apache license, version 2.0",
    "python software foundation",
    "psf",
)

# Owner-authorized, package-specific exceptions on 2026-12-24.
# Keep the global license allowlist unchanged. Each exception requires an exact
# package name, version, and installed license-metadata SHA-256. Any metadata or
# version change falls back to the normal fail-closed policy.
PACKAGE_LICENSE_EXCEPTIONS: dict[str, dict[str, str]] = {
    "scipy": {
        "version": "1.17.1",
        "metadata_sha256": "1b378d17851bc487bddae67bf9b2c26aff2ec64fa532dd54c1b7493af5585b8e",
        "reason": (
            "owner-authorized SciPy 1.17.1 only: BSD-3-Clause package metadata, "
            "GPL-3.0-or-later WITH GCC-exception-3.1 runtime, and LGPL-2.1-or-later "
            "bundled libquadmath notice"
        ),
    },
    "gemmi": {
        "version": "0.7.5",
        "metadata_sha256": "0eec76ef41999889cf69b6ad744f86f332f0c66dbe80d556c394fe23231f8caf",
        "reason": "owner-authorized Gemmi 0.7.5 MPL-2.0 as an unmodified external dependency only",
    },
}


def normalized_license(metadata: importlib.metadata.PackageMetadata) -> str:
    expression = metadata.get("License-Expression", "")
    legacy = metadata.get("License", "")
    classifiers = " ".join(
        item.removeprefix("License :: ")
        for item in metadata.get_all("Classifier", [])
        if item.startswith("License :: ")
    )
    return " ".join(part for part in (expression, legacy, classifiers) if part).strip()


def license_allowed(value: str) -> bool:
    lowered = value.lower()
    if not lowered or FORBIDDEN.search(value):
        return False
    if "lesser general public license" in lowered or "lgpl" in lowered:
        return "2.1" in lowered and "3.0" not in lowered
    if "general public license" in lowered:
        return False
    return any(marker in lowered for marker in ALLOWED_MARKERS)


def package_license_decision(name: str, version: str, value: str) -> tuple[bool, str]:
    canonical_name = canonicalize_name(name)
    exception = PACKAGE_LICENSE_EXCEPTIONS.get(canonical_name)
    if exception is None:
        allowed = license_allowed(value)
        detail = "allowed license metadata found" if allowed else "blocked or unverified license metadata"
        return allowed, detail

    if version != exception["version"]:
        return False, f"package exception requires version {exception['version']}, found {version}"
    metadata_hash = hashlib.sha256(value.encode("utf-8")).hexdigest()
    if metadata_hash != exception["metadata_sha256"]:
        return False, "package exception license metadata fingerprint does not match"
    return True, f"explicit package/version exception: {exception['reason']}"


def declared_dependencies() -> list[Requirement]:
    with PROJECT_FILE.open("rb") as handle:
        project = tomllib.load(handle)
    requirements = project.get("project", {}).get("dependencies", [])
    try:
        return [Requirement(requirement) for requirement in requirements]
    except InvalidRequirement as error:
        raise ValueError(f"Cannot parse dependency declaration: {error}") from error


def requirement_is_active(requirement: Requirement, parent_extras: tuple[str, ...]) -> bool:
    if requirement.marker is None:
        return True
    environment = default_environment()
    return any(
        requirement.marker.evaluate({**environment, "extra": extra})
        for extra in ("", *parent_extras)
    )


def dependency_closure(
    roots: list[Requirement],
) -> tuple[list[tuple[str, str, str, str]], list[str]]:
    pending: deque[tuple[Requirement, tuple[str, ...]]] = deque(
        (requirement, ()) for requirement in roots
    )
    visited: set[tuple[str, tuple[str, ...]]] = set()
    audited: dict[str, tuple[str, str, str]] = {}
    rejected: list[str] = []

    while pending:
        requirement, marker_extras = pending.popleft()
        if not requirement_is_active(requirement, marker_extras):
            continue
        name = canonicalize_name(requirement.name)
        selected_extras = tuple(sorted(requirement.extras))
        state = (name, selected_extras)
        if state in visited:
            continue
        visited.add(state)

        try:
            distribution = importlib.metadata.distribution(requirement.name)
        except importlib.metadata.PackageNotFoundError:
            rejected.append(f"{requirement.name}: required dependency is not installed")
            continue

        license_value = normalized_license(distribution.metadata)
        audited[name] = (requirement.name, distribution.version, license_value)
        for raw_requirement in distribution.requires or []:
            try:
                child = Requirement(raw_requirement)
            except InvalidRequirement:
                rejected.append(f"{requirement.name}: unparseable dependency metadata")
                continue
            if requirement_is_active(child, selected_extras):
                pending.append((child, selected_extras))

    records = [(name, *details) for name, details in sorted(audited.items())]
    return records, rejected


def main() -> int:
    dependencies = declared_dependencies()
    if not dependencies:
        print("License audit passed: no declared runtime dependencies")
        return 0

    audited, rejected = dependency_closure(dependencies)
    for canonical_name, display_name, version, license_value in audited:
        allowed, detail = package_license_decision(canonical_name, version, license_value)
        if allowed:
            print(f"{display_name}=={version}: {detail}")
        else:
            shown = license_value or "unknown"
            print(f"{display_name}=={version}: blocked or unverified license metadata: {shown}")
            rejected.append(f"{canonical_name}: {detail}")

    for message in rejected:
        print(message)

    if rejected:
        print(f"License audit failed for {len(rejected)} dependency issue(s)")
        return 1
    print(f"License audit passed for {len(audited)} installed runtime dependencies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
