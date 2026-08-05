from __future__ import annotations

import logging
import uuid

from sqlalchemy import select

from app.core.exceptions import ServiceError
from app.db.models import (
    Permission,
    Role,
    RoleChangeAudit,
    RolePermission,
    UserPlatformRole,
    WorkspaceMembership,
    WorkspaceMembershipRole,
)
from app.db.session import async_session_factory

logger = logging.getLogger(__name__)

# Named constants instead of raw strings at every call site - a typo in a
# permission key should be a Python NameError, not a permission check that
# silently always fails (or worse, always passes because both sides of a
# comparison have the same typo).
PLATFORM_USERS_MANAGE = "platform.users.manage"
PLATFORM_WORKSPACES_VIEW_ALL = "platform.workspaces.view_all"
PLATFORM_RAG_SETTINGS_MANAGE = "platform.rag_settings.manage"
WORKSPACE_MANAGE = "workspace.manage"
WORKSPACE_MEMBERS_MANAGE = "workspace.members.manage"
WORKSPACE_DOCUMENTS_DELETE = "workspace.documents.delete"

# Fixed keys/names - also mirrored in the RBAC migration
# (alembic/versions/4df4a4905646_add_rbac_roles_and_permissions.py) so a
# fresh DB is correct immediately; seed_rbac_defaults() below re-applies the
# same set idempotently on every boot so a hand-edited DB self-heals too.
_PERMISSIONS = [
    (PLATFORM_USERS_MANAGE, "List, promote/demote, and activate/deactivate any user"),
    (PLATFORM_WORKSPACES_VIEW_ALL, "View every workspace platform-wide, not just your own"),
    (PLATFORM_RAG_SETTINGS_MANAGE, "Change the platform-wide default LLM/chunking/embedding/reranker settings"),
    (WORKSPACE_MANAGE, "Rename or delete a workspace"),
    (WORKSPACE_MEMBERS_MANAGE, "Add, remove, or change the role of a workspace member"),
    (WORKSPACE_DOCUMENTS_DELETE, "Delete any document in a workspace, not just ones you uploaded"),
]
_PLATFORM_ADMIN_PERMISSIONS = [
    PLATFORM_USERS_MANAGE, PLATFORM_WORKSPACES_VIEW_ALL, PLATFORM_RAG_SETTINGS_MANAGE,
]
_WORKSPACE_OWNER_PERMISSIONS = [
    WORKSPACE_MANAGE, WORKSPACE_MEMBERS_MANAGE, WORKSPACE_DOCUMENTS_DELETE,
]
_SEEDED_ROLES = [
    ("platform_admin", "platform", _PLATFORM_ADMIN_PERMISSIONS),
    ("workspace_owner", "workspace", _WORKSPACE_OWNER_PERMISSIONS),
    ("workspace_member", "workspace", []),
]


async def seed_rbac_defaults() -> None:
    """Idempotently ensures the seeded permissions/roles/role_permissions
    exist - called once from _bootstrap_infra(), same "insert if missing"
    pattern as rag_settings.load_runtime_settings()."""
    async with async_session_factory() as session:
        existing_permissions = dict(
            (await session.execute(select(Permission.key, Permission.id))).all()
        )
        for key, description in _PERMISSIONS:
            if key not in existing_permissions:
                permission = Permission(id=str(uuid.uuid4()), key=key, description=description)
                session.add(permission)
                await session.flush()
                existing_permissions[key] = permission.id

        existing_roles = dict((await session.execute(select(Role.name, Role.id))).all())
        for name, scope, permission_keys in _SEEDED_ROLES:
            if name in existing_roles:
                continue
            role = Role(id=str(uuid.uuid4()), name=name, scope=scope, is_system=True)
            session.add(role)
            await session.flush()
            for key in permission_keys:
                session.add(
                    RolePermission(role_id=role.id, permission_id=existing_permissions[key])
                )

        await session.commit()
    logger.info("RBAC defaults seeded/verified")


async def _get_role(session, name: str, expected_scope: str) -> Role:
    result = await session.execute(select(Role).where(Role.name == name))
    role = result.scalar_one_or_none()
    if role is None or role.scope != expected_scope:
        raise ServiceError(f"Unknown {expected_scope} role: {name!r}", status_code=400)
    return role


async def get_platform_permissions(user_id: str) -> set[str]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Permission.key)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(UserPlatformRole, UserPlatformRole.role_id == RolePermission.role_id)
            .where(UserPlatformRole.user_id == user_id)
        )
        return {row[0] for row in result.all()}


async def get_workspace_permissions(user_id: str, workspace_id: str) -> set[str]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Permission.key)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(WorkspaceMembershipRole, WorkspaceMembershipRole.role_id == RolePermission.role_id)
            .join(
                WorkspaceMembership,
                WorkspaceMembership.id == WorkspaceMembershipRole.membership_id,
            )
            .where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user_id,
            )
        )
        return {row[0] for row in result.all()}


async def get_platform_role_names(user_id: str) -> list[str]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Role.name)
            .join(UserPlatformRole, UserPlatformRole.role_id == Role.id)
            .where(UserPlatformRole.user_id == user_id)
        )
        return [row[0] for row in result.all()]


async def get_workspace_role_names(membership_id: str) -> list[str]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Role.name)
            .join(WorkspaceMembershipRole, WorkspaceMembershipRole.role_id == Role.id)
            .where(WorkspaceMembershipRole.membership_id == membership_id)
        )
        return [row[0] for row in result.all()]


async def user_has_platform_permission(user_id: str, permission_key: str) -> bool:
    return permission_key in await get_platform_permissions(user_id)


async def user_has_workspace_permission(user_id: str, workspace_id: str, permission_key: str) -> bool:
    return permission_key in await get_workspace_permissions(user_id, workspace_id)


async def grant_platform_role(actor_id: str, target_user_id: str, role_name: str) -> None:
    async with async_session_factory() as session:
        role = await _get_role(session, role_name, expected_scope="platform")
        existing = await session.execute(
            select(UserPlatformRole).where(
                UserPlatformRole.user_id == target_user_id, UserPlatformRole.role_id == role.id
            )
        )
        if existing.scalar_one_or_none() is not None:
            return
        session.add(UserPlatformRole(user_id=target_user_id, role_id=role.id))
        session.add(
            RoleChangeAudit(
                id=str(uuid.uuid4()), actor_id=actor_id, target_user_id=target_user_id,
                workspace_id=None, role_name=role_name, action="granted",
            )
        )
        await session.commit()
    logger.info(
        "Platform role granted: role=%s target_user_id=%s actor_id=%s", role_name, target_user_id, actor_id
    )


async def revoke_platform_role(actor_id: str, target_user_id: str, role_name: str) -> None:
    async with async_session_factory() as session:
        role = await _get_role(session, role_name, expected_scope="platform")
        result = await session.execute(
            select(UserPlatformRole).where(
                UserPlatformRole.user_id == target_user_id, UserPlatformRole.role_id == role.id
            )
        )
        grant = result.scalar_one_or_none()
        if grant is None:
            return
        await session.delete(grant)
        session.add(
            RoleChangeAudit(
                id=str(uuid.uuid4()), actor_id=actor_id, target_user_id=target_user_id,
                workspace_id=None, role_name=role_name, action="revoked",
            )
        )
        await session.commit()
    logger.info(
        "Platform role revoked: role=%s target_user_id=%s actor_id=%s", role_name, target_user_id, actor_id
    )


async def grant_workspace_role(
    actor_id: str, membership_id: str, target_user_id: str, workspace_id: str, role_name: str
) -> None:
    async with async_session_factory() as session:
        role = await _get_role(session, role_name, expected_scope="workspace")
        existing = await session.execute(
            select(WorkspaceMembershipRole).where(
                WorkspaceMembershipRole.membership_id == membership_id,
                WorkspaceMembershipRole.role_id == role.id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            return
        session.add(WorkspaceMembershipRole(membership_id=membership_id, role_id=role.id))
        session.add(
            RoleChangeAudit(
                id=str(uuid.uuid4()), actor_id=actor_id, target_user_id=target_user_id,
                workspace_id=workspace_id, role_name=role_name, action="granted",
            )
        )
        await session.commit()
    logger.info(
        "Workspace role granted: role=%s membership_id=%s workspace_id=%s actor_id=%s",
        role_name, membership_id, workspace_id, actor_id,
    )


async def revoke_workspace_role(
    actor_id: str, membership_id: str, target_user_id: str, workspace_id: str, role_name: str
) -> None:
    async with async_session_factory() as session:
        role = await _get_role(session, role_name, expected_scope="workspace")
        result = await session.execute(
            select(WorkspaceMembershipRole).where(
                WorkspaceMembershipRole.membership_id == membership_id,
                WorkspaceMembershipRole.role_id == role.id,
            )
        )
        grant = result.scalar_one_or_none()
        if grant is None:
            return
        await session.delete(grant)
        session.add(
            RoleChangeAudit(
                id=str(uuid.uuid4()), actor_id=actor_id, target_user_id=target_user_id,
                workspace_id=workspace_id, role_name=role_name, action="revoked",
            )
        )
        await session.commit()
    logger.info(
        "Workspace role revoked: role=%s membership_id=%s workspace_id=%s actor_id=%s",
        role_name, membership_id, workspace_id, actor_id,
    )


async def list_role_change_audit(limit: int = 200) -> list[RoleChangeAudit]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(RoleChangeAudit).order_by(RoleChangeAudit.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())
