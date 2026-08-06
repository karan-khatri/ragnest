"""add workspaces and scope documents conversations

Revision ID: 3bf93c6031c2
Revises: 17cdaa50c44a
Create Date: 2026-08-04 02:41:47.332325

"""
import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.sql import column, table


# revision identifiers, used by Alembic.
revision: str = '3bf93c6031c2'
down_revision: Union[str, Sequence[str], None] = '17cdaa50c44a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('workspaces',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('created_by', sa.String(length=36), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('workspace_memberships',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('workspace_id', sa.String(length=36), nullable=False),
    sa.Column('user_id', sa.String(length=36), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('workspace_id', 'user_id', name='uq_workspace_member')
    )

    # workspace_id/conversation_id start nullable so existing rows survive the
    # ALTER; backfilled below, then locked to NOT NULL (workspace_id only).
    op.add_column('conversations', sa.Column('workspace_id', sa.String(length=36), nullable=True))
    op.add_column('documents', sa.Column('workspace_id', sa.String(length=36), nullable=True))
    op.add_column('documents', sa.Column('conversation_id', sa.String(length=36), nullable=True))
    op.create_foreign_key(None, 'conversations', 'workspaces', ['workspace_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key(None, 'documents', 'conversations', ['conversation_id'], ['id'], ondelete='SET NULL')
    op.create_foreign_key(None, 'documents', 'workspaces', ['workspace_id'], ['id'], ondelete='CASCADE')

    _backfill_personal_workspaces()

    op.alter_column('conversations', 'workspace_id', nullable=False)
    op.alter_column('documents', 'workspace_id', nullable=False)


def _backfill_personal_workspaces() -> None:
    """Give every pre-existing user a "Personal" workspace (as owner) and point
    their existing documents/conversations at it, so nothing is orphaned by the
    new NOT NULL workspace_id columns."""
    bind = op.get_bind()
    now = datetime.now(timezone.utc)

    users_t = table('users', column('id', sa.String))
    workspaces_t = table(
        'workspaces',
        column('id', sa.String), column('name', sa.String), column('created_by', sa.String),
        column('created_at', sa.DateTime(timezone=True)), column('updated_at', sa.DateTime(timezone=True)),
    )
    memberships_t = table(
        'workspace_memberships',
        column('id', sa.String), column('workspace_id', sa.String), column('user_id', sa.String),
        column('role', sa.String), column('created_at', sa.DateTime(timezone=True)),
    )
    documents_t = table('documents', column('user_id', sa.String), column('workspace_id', sa.String))
    conversations_t = table('conversations', column('user_id', sa.String), column('workspace_id', sa.String))

    user_ids = [row[0] for row in bind.execute(sa.select(users_t.c.id))]
    for user_id in user_ids:
        workspace_id = str(uuid.uuid4())
        bind.execute(workspaces_t.insert().values(
            id=workspace_id, name="Personal", created_by=user_id, created_at=now, updated_at=now,
        ))
        bind.execute(memberships_t.insert().values(
            id=str(uuid.uuid4()), workspace_id=workspace_id, user_id=user_id, role="owner", created_at=now,
        ))
        bind.execute(
            documents_t.update().where(documents_t.c.user_id == user_id).values(workspace_id=workspace_id)
        )
        bind.execute(
            conversations_t.update().where(conversations_t.c.user_id == user_id).values(workspace_id=workspace_id)
        )


def downgrade() -> None:
    """Downgrade schema."""
    # Autogenerate left these three as unfilled `None` placeholders - the FK
    # constraints were created above via op.create_foreign_key(None, ...)
    # (unnamed), so alembic couldn't know their names at codegen time.
    # Postgres auto-names an unnamed FK constraint "<table>_<column>_fkey";
    # confirmed against a live database that this is what actually exists.
    op.drop_constraint('documents_conversation_id_fkey', 'documents', type_='foreignkey')
    op.drop_constraint('documents_workspace_id_fkey', 'documents', type_='foreignkey')
    op.drop_column('documents', 'conversation_id')
    op.drop_column('documents', 'workspace_id')
    op.drop_constraint('conversations_workspace_id_fkey', 'conversations', type_='foreignkey')
    op.drop_column('conversations', 'workspace_id')
    op.drop_table('workspace_memberships')
    op.drop_table('workspaces')
