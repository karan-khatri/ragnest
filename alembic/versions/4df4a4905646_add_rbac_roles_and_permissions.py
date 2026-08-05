"""add rbac roles and permissions

Revision ID: 4df4a4905646
Revises: a3c8edffcb82
Create Date: 2026-08-05 12:00:00.000000

"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.sql import column, table


# revision identifiers, used by Alembic.
revision: str = '4df4a4905646'
down_revision: Union[str, Sequence[str], None] = 'a3c8edffcb82'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Fixed keys/names - source of truth also lives in app/services/permissions.py
# (seed_rbac_defaults() re-applies these idempotently on every boot, so a
# hand-edited production DB self-heals; this migration just gets a fresh DB
# to the same state without waiting for the app to start).
_PERMISSIONS = [
    ("platform.users.manage", "List, promote/demote, and activate/deactivate any user"),
    ("platform.workspaces.view_all", "View every workspace platform-wide, not just your own"),
    ("platform.rag_settings.manage", "Change the platform-wide default LLM/chunking/embedding/reranker settings"),
    ("workspace.manage", "Rename or delete a workspace"),
    ("workspace.members.manage", "Add, remove, or change the role of a workspace member"),
    ("workspace.documents.delete", "Delete any document in a workspace, not just ones you uploaded"),
]
_PLATFORM_ADMIN_PERMISSIONS = [
    "platform.users.manage", "platform.workspaces.view_all", "platform.rag_settings.manage",
]
_WORKSPACE_OWNER_PERMISSIONS = [
    "workspace.manage", "workspace.members.manage", "workspace.documents.delete",
]


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'permissions',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('key', sa.String(length=100), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('key'),
    )
    op.create_table(
        'roles',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('scope', sa.String(length=20), nullable=False),
        sa.Column('is_system', sa.Boolean(), nullable=False),
        sa.CheckConstraint("scope IN ('platform', 'workspace')", name='ck_role_scope'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )
    op.create_table(
        'role_permissions',
        sa.Column('role_id', sa.String(length=36), nullable=False),
        sa.Column('permission_id', sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(['permission_id'], ['permissions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['role_id'], ['roles.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('role_id', 'permission_id'),
    )
    op.create_table(
        'user_platform_roles',
        sa.Column('user_id', sa.String(length=36), nullable=False),
        sa.Column('role_id', sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(['role_id'], ['roles.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'role_id'),
    )
    op.create_table(
        'workspace_membership_roles',
        sa.Column('membership_id', sa.String(length=36), nullable=False),
        sa.Column('role_id', sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(['membership_id'], ['workspace_memberships.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['role_id'], ['roles.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('membership_id', 'role_id'),
    )
    op.create_table(
        'role_change_audit',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('actor_id', sa.String(length=36), nullable=True),
        sa.Column('target_user_id', sa.String(length=36), nullable=False),
        sa.Column('workspace_id', sa.String(length=36), nullable=True),
        sa.Column('role_name', sa.String(length=50), nullable=False),
        sa.Column('action', sa.String(length=10), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("action IN ('granted', 'revoked')", name='ck_audit_action'),
        sa.ForeignKeyConstraint(['actor_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['target_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )

    _seed_and_backfill()

    op.drop_column('users', 'role')
    op.drop_column('workspace_memberships', 'role')


def _seed_and_backfill() -> None:
    bind = op.get_bind()

    permissions_t = table(
        'permissions', column('id', sa.String), column('key', sa.String), column('description', sa.String),
    )
    roles_t = table(
        'roles', column('id', sa.String), column('name', sa.String),
        column('scope', sa.String), column('is_system', sa.Boolean),
    )
    role_permissions_t = table(
        'role_permissions', column('role_id', sa.String), column('permission_id', sa.String),
    )
    user_platform_roles_t = table(
        'user_platform_roles', column('user_id', sa.String), column('role_id', sa.String),
    )
    workspace_membership_roles_t = table(
        'workspace_membership_roles', column('membership_id', sa.String), column('role_id', sa.String),
    )
    users_t = table('users', column('id', sa.String), column('role', sa.String))
    memberships_t = table(
        'workspace_memberships', column('id', sa.String), column('role', sa.String),
    )

    permission_ids: dict[str, str] = {}
    for key, description in _PERMISSIONS:
        permission_id = str(uuid.uuid4())
        permission_ids[key] = permission_id
        bind.execute(permissions_t.insert().values(id=permission_id, key=key, description=description))

    role_ids: dict[str, str] = {}
    for name, scope, permission_keys in [
        ("platform_admin", "platform", _PLATFORM_ADMIN_PERMISSIONS),
        ("workspace_owner", "workspace", _WORKSPACE_OWNER_PERMISSIONS),
        ("workspace_member", "workspace", []),
    ]:
        role_id = str(uuid.uuid4())
        role_ids[name] = role_id
        bind.execute(roles_t.insert().values(id=role_id, name=name, scope=scope, is_system=True))
        for key in permission_keys:
            bind.execute(role_permissions_t.insert().values(
                role_id=role_id, permission_id=permission_ids[key],
            ))

    # Backfill existing data so nobody loses access when the old columns drop.
    for row in bind.execute(sa.select(users_t.c.id).where(users_t.c.role == 'admin')):
        bind.execute(user_platform_roles_t.insert().values(
            user_id=row[0], role_id=role_ids["platform_admin"],
        ))
    for row in bind.execute(sa.select(memberships_t.c.id, memberships_t.c.role)):
        membership_id, old_role = row
        role_name = "workspace_owner" if old_role == "owner" else "workspace_member"
        bind.execute(workspace_membership_roles_t.insert().values(
            membership_id=membership_id, role_id=role_ids[role_name],
        ))


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('workspace_memberships', sa.Column('role', sa.String(length=20), nullable=True))
    op.add_column('users', sa.Column('role', sa.String(length=20), nullable=True))

    bind = op.get_bind()

    users_t = table('users', column('id', sa.String), column('role', sa.String))
    memberships_t = table('workspace_memberships', column('id', sa.String), column('role', sa.String))
    roles_t = table('roles', column('id', sa.String), column('name', sa.String))
    user_platform_roles_t = table('user_platform_roles', column('user_id', sa.String), column('role_id', sa.String))
    workspace_membership_roles_t = table(
        'workspace_membership_roles', column('membership_id', sa.String), column('role_id', sa.String),
    )

    admin_role_id = bind.execute(sa.select(roles_t.c.id).where(roles_t.c.name == 'platform_admin')).scalar()
    owner_role_id = bind.execute(sa.select(roles_t.c.id).where(roles_t.c.name == 'workspace_owner')).scalar()

    bind.execute(users_t.update().values(role='user'))
    if admin_role_id is not None:
        admin_user_ids = [
            row[0] for row in bind.execute(
                sa.select(user_platform_roles_t.c.user_id).where(
                    user_platform_roles_t.c.role_id == admin_role_id
                )
            )
        ]
        if admin_user_ids:
            bind.execute(users_t.update().where(users_t.c.id.in_(admin_user_ids)).values(role='admin'))

    bind.execute(memberships_t.update().values(role='member'))
    if owner_role_id is not None:
        owner_membership_ids = [
            row[0] for row in bind.execute(
                sa.select(workspace_membership_roles_t.c.membership_id).where(
                    workspace_membership_roles_t.c.role_id == owner_role_id
                )
            )
        ]
        if owner_membership_ids:
            bind.execute(
                memberships_t.update().where(memberships_t.c.id.in_(owner_membership_ids)).values(role='owner')
            )

    op.alter_column('users', 'role', nullable=False)
    op.alter_column('workspace_memberships', 'role', nullable=False)

    op.drop_table('role_change_audit')
    op.drop_table('workspace_membership_roles')
    op.drop_table('user_platform_roles')
    op.drop_table('role_permissions')
    op.drop_table('roles')
    op.drop_table('permissions')
