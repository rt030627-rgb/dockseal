#!/usr/bin/env python3
"""Audit declared runtime dependencies for known core-license restrictions."""

from __future__ import annotations

import importlib.metadata
import re
import sys
import tomllib
from pathlib import Path

PROJECT_FILE = Path(__file__).resolve().parents[1] / "pyproject.toml"
PACKAGE_PATTERN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")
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


def declared_dependencies() -> list[str]:
    with PROJECT_FILE.open("rb") as handle:
        project = tomllib.load(handle)
    requirements = project.get("project", {}).get("dependencies", [])
    names: list[str] = []
    for requirement in requirements:
        match = PACKAGE_PATTERN.match(requirement)
        if match is None:
            raise ValueError(f"Cannot parse dependency declaration: {requirement}")
        names.append(match.group(1))
    return names


def main() -> int:
    dependencies = declared_dependencies()
    if not dependencies:
        print("License audit passed: no declared runtime dependencies")
        return 0

    rejected: list[str] = []
    for name in dependencies:
        try:
            distribution = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            print(f"{name}: not installed, license cannot be verified")
            rejected.append(name)
            continue
        license_value = normalized_license(distribution.metadata)
        if license_allowed(license_value):
            print(f"{name}: allowed license metadata found")
        else:
            shown = license_value or "unknown"
            print(f"{name}: blocked or unverified license metadata: {shown}")
            rejected.append(name)

    if rejected:
        print(f"License audit failed for {len(rejected)} declared dependency/dependencies")
        return 1
    print("License audit passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
