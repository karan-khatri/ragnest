"""add rank to roles

Revision ID: 69d218254355
Revises: e2c152bc31e4
Create Date: 2026-08-06 01:18:58.441516

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.sql import column, table


# revision identifiers, used by Alembic.
revision: str = '69d218254355'
down_revision: Union[str, Sequence[str], None] = 'e2c152bc31e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('roles', sa.Column('rank', sa.Integer(), nullable=True))

    roles_table = table('roles', column('name', sa.String), column('rank', sa.Integer))
    bind = op.get_bind()
    # Seeded roles: 0 = highest authority (platform_admin, workspace_owner);
    # workspace_member and any other pre-existing custom role default to 100.
    bind.execute(roles_table.update().where(roles_table.c.name == 'platform_admin').values(rank=0))
    bind.execute(roles_table.update().where(roles_table.c.name == 'workspace_owner').values(rank=0))
    bind.execute(roles_table.update().where(roles_table.c.rank.is_(None)).values(rank=100))

    op.alter_column('roles', 'rank', nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('roles', 'rank')
