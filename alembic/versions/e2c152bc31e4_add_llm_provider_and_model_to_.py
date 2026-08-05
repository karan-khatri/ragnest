"""add llm provider and model to conversations and messages

Revision ID: e2c152bc31e4
Revises: c050dead0eb7
Create Date: 2026-08-05 18:50:50.369001

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e2c152bc31e4'
down_revision: Union[str, Sequence[str], None] = 'c050dead0eb7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('conversations', sa.Column('llm_provider', sa.String(length=50), nullable=True))
    op.add_column('conversations', sa.Column('llm_model', sa.String(length=255), nullable=True))
    op.add_column('messages', sa.Column('llm_provider', sa.String(length=50), nullable=True))
    op.add_column('messages', sa.Column('llm_model', sa.String(length=255), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('messages', 'llm_model')
    op.drop_column('messages', 'llm_provider')
    op.drop_column('conversations', 'llm_model')
    op.drop_column('conversations', 'llm_provider')
