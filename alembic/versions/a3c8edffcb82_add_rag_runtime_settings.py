"""add rag runtime settings

Revision ID: a3c8edffcb82
Revises: 99957e9665c5
Create Date: 2026-08-05 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3c8edffcb82'
down_revision: Union[str, Sequence[str], None] = '99957e9665c5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'rag_runtime_settings',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('llm_provider', sa.String(length=50), nullable=False),
        sa.Column('llm_model', sa.String(length=255), nullable=False),
        sa.Column('chunking_strategy', sa.String(length=50), nullable=False),
        sa.Column('embedding_provider', sa.String(length=50), nullable=False),
        sa.Column('ollama_embedding_model', sa.String(length=255), nullable=False),
        sa.Column('st_embedding_model', sa.String(length=255), nullable=False),
        sa.Column('reranker_provider', sa.String(length=50), nullable=False),
        sa.Column('rag_reranker_model', sa.String(length=255), nullable=False),
        sa.Column('updated_by', sa.String(length=36), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('rag_runtime_settings')
