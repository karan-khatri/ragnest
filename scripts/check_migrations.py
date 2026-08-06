#!/usr/bin/env python
"""Fails if any Alembic migration has an unfilled autogenerate placeholder:

1. upgrade()/downgrade() that's still the empty `pass` stub `alembic
   revision` generates. This project's shared dev environment has, twice,
   had a live-reloading `uvicorn --reload` server pick up and "apply" a
   freshly-generated empty stub before its real content was written -
   silently stamping `alembic_version` as if the migration had actually run,
   even though the columns/tables it was meant to add never got created (see
   docs/DECISIONS.md). This script can't prevent that specific race, but it
   does catch the other way an empty stub can slip through: one committed to
   git by mistake, never filled in at all.

2. A literal `None` constraint name passed to op.drop_constraint(). This is
   what autogenerate emits for an unnamed constraint (e.g. one created via
   op.create_foreign_key(None, ...)), since it can't know the DB-assigned
   name at codegen time - left as `None` (rather than a resolved name), it
   raises at downgrade time. Happened for real in
   3bf93c6031c2_add_workspaces_and_scope_documents_.py: three FK constraints
   downgrade()-dropped as `op.drop_constraint(None, ...)`, silently broken
   until someone actually ran the downgrade.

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


def _none_constraint_drop_calls(func: ast.FunctionDef) -> list[int]:
    """Line numbers of any op.drop_constraint(None, ...) call in this
    function - the unfilled autogenerate placeholder for an unnamed
    constraint, left as a literal None instead of the real DB-assigned name."""
    lines: list[int] = []
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "drop_constraint"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value is None
        ):
            lines.append(node.lineno)
    return lines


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
                for lineno in _none_constraint_drop_calls(node):
                    failures.append(
                        f"{path.name}:{lineno}: {node.name}() has an unfilled "
                        "`op.drop_constraint(None, ...)` placeholder - fill in the real "
                        "constraint name"
                    )

    if failures:
        print("Broken Alembic migration(s) found:")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    print(f"Checked {len(paths)} migration file(s) - all have real content.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
