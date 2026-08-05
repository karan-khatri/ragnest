"""add soft delete to documents conversations workspaces

Revision ID: c050dead0eb7
Revises: 4df4a4905646
Create Date: 2026-08-05 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c050dead0eb7'
down_revision: Union[str, Sequence[str], None] = '4df4a4905646'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('documents', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('conversations', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('workspaces', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('workspaces', 'deleted_at')
    op.drop_column('conversations', 'deleted_at')
    op.drop_column('documents', 'deleted_at')
