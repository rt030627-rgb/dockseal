#!/usr/bin/env python3
"""Inspect Python files under src/, scripts/, and tests/ for discarded broad exceptions.

CI passes all three directories explicitly so tests and maintenance scripts share
the same silent-exception gate as the runtime package.
"""

from __future__ import annotations

import argparse
import ast
from pathlib import Path


def python_files(paths: list[Path]) -> list[Path]:
    files: set[Path] = set()
    for path in paths:
        if path.is_file() and path.suffix == ".py":
            files.add(path)
        elif path.is_dir():
            files.update(path.rglob("*.py"))
    return sorted(files)


def is_broad_exception(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    if isinstance(handler.type, ast.Name):
        return handler.type.id in {"Exception", "BaseException"}
    if isinstance(handler.type, ast.Tuple):
        return any(isinstance(item, ast.Name) and item.id in {"Exception", "BaseException"} for item in handler.type.elts)
    return False


def contains_continue(nodes: list[ast.stmt]) -> bool:
    return any(isinstance(node, ast.Continue) for statement in nodes for node in ast.walk(statement))


def is_discarding_handler(handler: ast.ExceptHandler) -> bool:
    if not is_broad_exception(handler):
        return False
    if len(handler.body) == 1 and isinstance(handler.body[0], ast.Pass):
        return True
    return contains_continue(handler.body)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Python files or directories to inspect")
    args = parser.parse_args()

    violations: list[tuple[Path, int]] = []
    for path in python_files(args.paths):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and is_discarding_handler(node):
                violations.append((path, node.lineno))

    if violations:
        for path, line_number in violations:
            print(f"{path}:{line_number}: broad exception handler discards or skips the failure")
        return 1

    print("Silent-exception check passed: 0 violations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
