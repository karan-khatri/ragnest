"""add parser to documents

Revision ID: b7d41c9e5a10
Revises: 0a3190d60dc6
Create Date: 2026-11-26

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7d41c9e5a10"
down_revision: str | Sequence[str] | None = "0a3190d60dc6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("parser", sa.String(length=20), nullable=False, server_default="pymupdf"),
    )


def downgrade() -> None:
    op.drop_column("documents", "parser")
