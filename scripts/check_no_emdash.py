#!/usr/bin/env python3
"""Scan repository source and documentation files for prohibited U+2014 characters.

The default scan covers .md, .py, .yaml, .yml, .json, and .ipynb files. Raw
benchmark data, virtual environments, VCS metadata, and build/cache directories
are excluded. Explicit paths use the same extension filter.
"""

from __future__ import annotations

import argparse
from pathlib import Path

EMDASH = chr(0x2014)
SCAN_SUFFIXES = {".md", ".py", ".yaml", ".yml", ".json", ".ipynb"}
SKIP_PARTS = {
    ".git",
    ".venv",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    "artifacts",
    "build",
    "data",
    "dist",
}


def _included(path: Path) -> bool:
    return path.suffix.lower() in SCAN_SUFFIXES and not SKIP_PARTS.intersection(path.parts)


def source_files(paths: list[Path]) -> list[Path]:
    found: set[Path] = set()
    roots = paths or [Path.cwd()]
    for path in roots:
        if path.is_dir():
            found.update(candidate for candidate in path.rglob("*") if candidate.is_file() and _included(candidate))
        elif path.is_file() and _included(path):
            found.add(path)
    return sorted(found)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, help="files or directories to inspect")
    args = parser.parse_args()

    files = source_files(args.paths)
    violations: list[tuple[Path, int]] = []
    for path in files:
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if EMDASH in line:
                violations.append((path, line_number))

    if violations:
        for path, line_number in violations:
            print(f"{path}:{line_number}: prohibited U+2014 character")
        return 1

    print(f"Repository source/documentation em-dash check passed: 0 violations across {len(files)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
