from __future__ import annotations

import ast
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from check_migrations import _is_empty_stub, _none_constraint_drop_calls  # noqa: E402


def _parse_function(source: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    func = tree.body[0]
    assert isinstance(func, ast.FunctionDef)
    return func


def test_is_empty_stub_flags_a_bare_pass_body() -> None:
    func = _parse_function("def upgrade():\n    pass\n")
    assert _is_empty_stub(func) is True


def test_is_empty_stub_ignores_a_docstring_only_body() -> None:
    """A docstring-then-pass body is still an unfilled stub."""
    func = _parse_function('def upgrade():\n    """Upgrade schema."""\n    pass\n')
    assert _is_empty_stub(func) is True


def test_is_empty_stub_false_for_real_content() -> None:
    func = _parse_function("def upgrade():\n    op.create_table('t')\n")
    assert _is_empty_stub(func) is False


def test_none_constraint_drop_calls_flags_unfilled_placeholder() -> None:
    func = _parse_function(
        "def downgrade():\n    op.drop_constraint(None, 'documents', type_='foreignkey')\n"
    )
    assert _none_constraint_drop_calls(func) == [2]


def test_none_constraint_drop_calls_ignores_a_real_constraint_name() -> None:
    func = _parse_function(
        "def downgrade():\n"
        "    op.drop_constraint('documents_workspace_id_fkey', 'documents', type_='foreignkey')\n"
    )
    assert _none_constraint_drop_calls(func) == []
