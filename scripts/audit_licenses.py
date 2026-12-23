#!/usr/bin/env python3
"""Audit declared runtime dependencies for known core-license restrictions."""

from __future__ import annotations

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
) -> tuple[list[tuple[str, str]], list[str]]:
    pending: deque[tuple[Requirement, tuple[str, ...]]] = deque(
        (requirement, ()) for requirement in roots
    )
    visited: set[tuple[str, tuple[str, ...]]] = set()
    audited: dict[str, tuple[str, str]] = {}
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
        audited[name] = (requirement.name, license_value)
        for raw_requirement in distribution.requires or []:
            try:
                child = Requirement(raw_requirement)
            except InvalidRequirement:
                rejected.append(f"{requirement.name}: unparseable dependency metadata")
                continue
            if requirement_is_active(child, selected_extras):
                pending.append((child, selected_extras))

    return list(audited.values()), rejected


def main() -> int:
    dependencies = declared_dependencies()
    if not dependencies:
        print("License audit passed: no declared runtime dependencies")
        return 0

    audited, rejected = dependency_closure(dependencies)
    for name, license_value in sorted(audited):
        if license_allowed(license_value):
            print(f"{name}: allowed license metadata found")
        else:
            shown = license_value or "unknown"
            print(f"{name}: blocked or unverified license metadata: {shown}")
            rejected.append(f"{name}: blocked or unverified license metadata")

    for message in rejected:
        print(message)

    if rejected:
        print(f"License audit failed for {len(rejected)} dependency issue(s)")
        return 1
    print(f"License audit passed for {len(audited)} installed runtime dependencies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
