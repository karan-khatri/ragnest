"""add indexes on foreign key columns

Revision ID: 1a187bdb8c65
Revises: 69d218254355
Create Date: 2026-08-06 11:38:56.424147

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1a187bdb8c65'
down_revision: Union[str, Sequence[str], None] = '69d218254355'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Every index added here matches an `index=True` added to the corresponding
# mapped_column() in db/models.py in the same change, so a fresh SQLite test
# DB (created via Base.metadata.create_all(), which never runs Alembic) and
# a real Postgres deployment (migrated) end up with the same indexes.
_INDEXES = [
    ("ix_workspaces_created_by", "workspaces", "created_by"),
    ("ix_workspace_memberships_user_id", "workspace_memberships", "user_id"),
    ("ix_documents_user_id", "documents", "user_id"),
    ("ix_documents_workspace_id", "documents", "workspace_id"),
    ("ix_documents_conversation_id", "documents", "conversation_id"),
    ("ix_conversations_user_id", "conversations", "user_id"),
    ("ix_conversations_workspace_id", "conversations", "workspace_id"),
    ("ix_messages_conversation_id", "messages", "conversation_id"),
    ("ix_role_permissions_permission_id", "role_permissions", "permission_id"),
    ("ix_user_platform_roles_role_id", "user_platform_roles", "role_id"),
    ("ix_workspace_membership_roles_role_id", "workspace_membership_roles", "role_id"),
    ("ix_role_change_audit_actor_id", "role_change_audit", "actor_id"),
    ("ix_role_change_audit_target_user_id", "role_change_audit", "target_user_id"),
    ("ix_role_change_audit_workspace_id", "role_change_audit", "workspace_id"),
]


def upgrade() -> None:
    """Upgrade schema."""
    for index_name, table_name, column_name in _INDEXES:
        op.create_index(index_name, table_name, [column_name])


def downgrade() -> None:
    """Downgrade schema."""
    for index_name, table_name, _ in reversed(_INDEXES):
        op.drop_index(index_name, table_name=table_name)
