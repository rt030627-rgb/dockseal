"""Verify the active installed dependency closure against uv.lock."""

from __future__ import annotations

import importlib.metadata
import sys
import tomllib
from collections import deque
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from dockseal.manifest import EnvironmentMismatchError


def verify_locked_environment(project_dir: Path) -> dict[str, str]:
    """Check each active declared dependency and its installed transitive closure.

    The lock includes platform-specific packages which are not necessarily active;
    those are checked only if their installed metadata marks them as required.
    """
    if sys.version_info[:2] != (3, 11):
        raise EnvironmentMismatchError("Python 3.11 is required by the project")
    try:
        with (project_dir / "pyproject.toml").open("rb") as stream:
            project = tomllib.load(stream)
        with (project_dir / "uv.lock").open("rb") as stream:
            lock = tomllib.load(stream)
        roots = [Requirement(item) for item in project["project"]["dependencies"]]
        packages = lock["package"]
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise EnvironmentMismatchError(f"Cannot load environment lock: {error}") from error

    locked: dict[str, set[str]] = {}
    for package in packages:
        if "name" not in package or "version" not in package:
            raise EnvironmentMismatchError("A lock entry lacks name or version")
        name = canonicalize_name(package["name"])
        locked.setdefault(name, set()).add(package["version"])

    pending = deque((requirement, ()) for requirement in roots)
    visited: set[tuple[str, tuple[str, ...]]] = set()
    versions: dict[str, str] = {}
    while pending:
        requirement, parent_extras = pending.popleft()
        marker_env = default_environment()
        if requirement.marker is not None and not any(
            requirement.marker.evaluate({**marker_env, "extra": extra})
            for extra in ("", *parent_extras)
        ):
            continue
        name = canonicalize_name(requirement.name)
        extras = tuple(sorted(requirement.extras))
        state = (name, extras)
        if state in visited:
            continue
        visited.add(state)
        try:
            dist = importlib.metadata.distribution(requirement.name)
        except importlib.metadata.PackageNotFoundError as error:
            raise EnvironmentMismatchError(f"Missing required dependency: {name}") from error
        version = dist.version
        if version not in locked.get(name, set()) or not requirement.specifier.contains(
            version, prereleases=True
        ):
            raise EnvironmentMismatchError(
                f"Dependency {name} installed={version}, lock={sorted(locked.get(name, set()))}, "
                f"requirement={requirement}"
            )
        versions[name] = version
        for dependency in dist.requires or []:
            try:
                child = Requirement(dependency)
            except ValueError as error:
                raise EnvironmentMismatchError(f"Invalid dependency metadata for {name}") from error
            pending.append((child, extras))
    return dict(sorted(versions.items()))
