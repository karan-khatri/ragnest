#!/usr/bin/env python
"""Fails if any Alembic migration's upgrade()/downgrade() is still the
unfilled `pass` stub that `alembic revision` generates.

This project's shared dev environment has, twice, had a live-reloading
`uvicorn --reload` server pick up and "apply" a freshly-generated empty stub
before its real content was written - silently stamping `alembic_version` as
if the migration had actually run, even though the columns/tables it was
meant to add never got created (see docs/DECISIONS.md). This script can't
prevent that specific race, but it does catch the other way an empty stub
can slip through: one committed to git by mistake, never filled in at all.

Run directly (`python scripts/check_migrations.py`) or via CI.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

VERSIONS_DIR = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _is_docstring(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
    )


def _is_empty_stub(func: ast.FunctionDef) -> bool:
    body = [stmt for stmt in func.body if not _is_docstring(stmt)]
    return len(body) == 1 and isinstance(body[0], ast.Pass)


def main() -> int:
    if not VERSIONS_DIR.is_dir():
        print(f"No such directory: {VERSIONS_DIR}", file=sys.stderr)
        return 1

    paths = sorted(VERSIONS_DIR.glob("*.py"))
    failures: list[str] = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in ("upgrade", "downgrade"):
                if _is_empty_stub(node):
                    failures.append(f"{path.name}: {node.name}() is an unfilled `pass` stub")

    if failures:
        print("Empty/unfilled Alembic migration(s) found:")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    print(f"Checked {len(paths)} migration file(s) - all have real content.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
