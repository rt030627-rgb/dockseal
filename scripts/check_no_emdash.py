#!/usr/bin/env python3
"""Fail if Markdown files contain the prohibited U+2014 character."""

from __future__ import annotations

import argparse
from pathlib import Path

EMDASH = chr(0x2014)


def markdown_files(paths: list[Path]) -> list[Path]:
    found: set[Path] = set()
    if paths:
        for path in paths:
            if path.is_dir():
                found.update(candidate for candidate in path.rglob("*.md") if ".git" not in candidate.parts)
            elif path.suffix.lower() == ".md":
                found.add(path)
    else:
        found.update(candidate for candidate in Path.cwd().rglob("*.md") if ".git" not in candidate.parts)
    return sorted(found)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, help="Markdown files or directories to inspect")
    args = parser.parse_args()

    violations: list[tuple[Path, int]] = []
    for path in markdown_files(args.paths):
        if not path.is_file():
            continue
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if EMDASH in line:
                violations.append((path, line_number))

    if violations:
        for path, line_number in violations:
            print(f"{path}:{line_number}: prohibited U+2014 character")
        return 1

    print("Markdown em-dash check passed: 0 violations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
