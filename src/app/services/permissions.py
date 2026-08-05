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
PLATFORM_ROLES_MANAGE = "platform.roles.manage"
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
    (PLATFORM_ROLES_MANAGE, "Create/delete custom roles and change which permissions a role grants"),
    (WORKSPACE_MANAGE, "Rename or delete a workspace"),
    (WORKSPACE_MEMBERS_MANAGE, "Add, remove, or change the role of a workspace member"),
    (WORKSPACE_DOCUMENTS_DELETE, "Delete any document in a workspace, not just ones you uploaded"),
]
_PLATFORM_ADMIN_PERMISSIONS = [
    PLATFORM_USERS_MANAGE, PLATFORM_WORKSPACES_VIEW_ALL, PLATFORM_RAG_SETTINGS_MANAGE,
    PLATFORM_ROLES_MANAGE,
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
    pattern as rag_settings.load_runtime_settings(). Also re-attaches any
    permission newly added to a seeded role's set in code (e.g. a future
    release extending what platform_admin can do) to that role even if it
    already existed from a previous boot - otherwise a role defined here
    gaining a new permission would silently never take effect on an
    existing deployment."""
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
                role_id = existing_roles[name]
            else:
                role = Role(id=str(uuid.uuid4()), name=name, scope=scope, is_system=True)
                session.add(role)
                await session.flush()
                role_id = role.id

            existing_role_permission_ids = set(
                (
                    await session.execute(
                        select(RolePermission.permission_id).where(RolePermission.role_id == role_id)
                    )
                )
                .scalars()
                .all()
            )
            for key in permission_keys:
                permission_id = existing_permissions[key]
                if permission_id not in existing_role_permission_ids:
                    session.add(RolePermission(role_id=role_id, permission_id=permission_id))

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


async def list_all_permissions() -> list[Permission]:
    async with async_session_factory() as session:
        result = await session.execute(select(Permission).order_by(Permission.key))
        return list(result.scalars().all())


async def list_all_roles() -> list[tuple[Role, list[str]]]:
    """Every role (seeded and custom) with its current permission keys - for
    the role-management UI, not the hot-path permission checks above."""
    async with async_session_factory() as session:
        roles = (
            (await session.execute(select(Role).order_by(Role.scope, Role.name))).scalars().all()
        )
        roles_with_permissions: list[tuple[Role, list[str]]] = []
        for role in roles:
            permission_keys = (
                await session.execute(
                    select(Permission.key)
                    .join(RolePermission, RolePermission.permission_id == Permission.id)
                    .where(RolePermission.role_id == role.id)
                )
            ).scalars().all()
            roles_with_permissions.append((role, list(permission_keys)))
        return roles_with_permissions


async def create_role(name: str, scope: str, permission_keys: list[str]) -> Role:
    if scope not in ("platform", "workspace"):
        raise ServiceError(f"Invalid scope: {scope!r} (must be 'platform' or 'workspace')", status_code=400)

    async with async_session_factory() as session:
        existing = await session.execute(select(Role).where(Role.name == name))
        if existing.scalar_one_or_none() is not None:
            raise ServiceError(f"A role named {name!r} already exists", status_code=400)

        available_permissions = dict(
            (await session.execute(select(Permission.key, Permission.id))).all()
        )
        unknown_keys = [key for key in permission_keys if key not in available_permissions]
        if unknown_keys:
            raise ServiceError(f"Unknown permission key(s): {unknown_keys}", status_code=400)

        role = Role(id=str(uuid.uuid4()), name=name, scope=scope, is_system=False)
        session.add(role)
        await session.flush()
        for key in permission_keys:
            session.add(RolePermission(role_id=role.id, permission_id=available_permissions[key]))
        await session.commit()
        await session.refresh(role)
    logger.info("Custom role created: name=%s scope=%s permissions=%s", name, scope, permission_keys)
    return role


async def delete_role(role_id: str) -> None:
    """Deletes any role, including built-in seeded ones - full control over
    roles is intentional here, not just custom ones. Every existing grant of
    it (UserPlatformRole/WorkspaceMembershipRole/RolePermission rows)
    cascades via each table's ON DELETE CASCADE foreign key to roles.id -
    anyone holding it simply loses it, no separate cleanup needed here.

    Deleting a seeded role that services/workspaces.py looks up by name
    (workspace_owner, workspace_member) will make create_workspace()/
    add_member() fail with "Role not seeded" until the app's next restart,
    when seed_rbac_defaults() recreates it - a deliberate consequence of
    full control, not a bug to guard against here."""
    async with async_session_factory() as session:
        role = await session.get(Role, role_id)
        if role is None:
            raise ServiceError("Role not found", status_code=404)
        role_name = role.name
        await session.delete(role)
        await session.commit()
    logger.info("Role deleted: id=%s name=%s", role_id, role_name)


async def set_role_permission(role_id: str, permission_key: str, grant: bool) -> None:
    """Adds or removes a single permission from a role - works on seeded
    roles too (only deleting a seeded role is blocked, not editing what it
    grants), so e.g. platform_admin's permission set can itself be tuned."""
    async with async_session_factory() as session:
        role = await session.get(Role, role_id)
        if role is None:
            raise ServiceError("Role not found", status_code=404)

        permission = (
            await session.execute(select(Permission).where(Permission.key == permission_key))
        ).scalar_one_or_none()
        if permission is None:
            raise ServiceError(f"Unknown permission key: {permission_key!r}", status_code=400)

        existing = await session.execute(
            select(RolePermission).where(
                RolePermission.role_id == role_id, RolePermission.permission_id == permission.id
            )
        )
        grant_row = existing.scalar_one_or_none()
        if grant and grant_row is None:
            session.add(RolePermission(role_id=role_id, permission_id=permission.id))
            await session.commit()
        elif not grant and grant_row is not None:
            await session.delete(grant_row)
            await session.commit()
    logger.info(
        "Role permission %s: role_id=%s permission=%s",
        "granted" if grant else "revoked",
        role_id,
        permission_key,
    )


async def list_role_change_audit(limit: int = 200) -> list[RoleChangeAudit]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(RoleChangeAudit).order_by(RoleChangeAudit.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())
