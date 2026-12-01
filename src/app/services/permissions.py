from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ServiceError
from app.db.models import (
    Permission,
    Role,
    RoleChangeAudit,
    RolePermission,
    UserPlatformRole,
    Workspace,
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
# (name, scope, permission_keys, rank) - rank: lower = more senior, 0 = top.
# See Role's docstring (db/models.py) for the full rank/scope semantics.
_SEEDED_ROLES = [
    ("platform_admin", "platform", _PLATFORM_ADMIN_PERMISSIONS, 0),
    ("workspace_owner", "workspace", _WORKSPACE_OWNER_PERMISSIONS, 0),
    ("workspace_member", "workspace", [], 100),
]

# Effective rank returned for a user who holds no role in the relevant scope
# - larger than any real rank, so "no role" always compares as "no authority."
NO_RANK = 10**9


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

        existing_roles = {
            row[0]: row[1]
            for row in (await session.execute(select(Role.name, Role.id))).all()
        }
        for name, scope, permission_keys, rank in _SEEDED_ROLES:
            if name in existing_roles:
                role_id = existing_roles[name]
                # Self-heal rank too, same reasoning as permissions below - a
                # future change to a seeded role's rank in code should take
                # effect on an existing deployment, not just a fresh one.
                await session.execute(
                    update(Role).where(Role.id == role_id, Role.rank != rank).values(rank=rank)
                )
            else:
                role = Role(id=str(uuid.uuid4()), name=name, scope=scope, rank=rank, is_system=True)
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


async def get_effective_platform_rank(user_id: str) -> int:
    """Lowest (most senior) rank among the user's platform role grants.
    NO_RANK if they hold none - "no role" always compares as "no authority,"
    so such a user can never manage/grant any platform role."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(func.min(Role.rank))
            .join(UserPlatformRole, UserPlatformRole.role_id == Role.id)
            .where(UserPlatformRole.user_id == user_id)
        )
        rank = result.scalar_one_or_none()
        return NO_RANK if rank is None else rank


async def get_effective_workspace_rank(user_id: str, workspace_id: str) -> int:
    """Same as get_effective_platform_rank, scoped to one workspace."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(func.min(Role.rank))
            .join(WorkspaceMembershipRole, WorkspaceMembershipRole.role_id == Role.id)
            .join(
                WorkspaceMembership,
                WorkspaceMembership.id == WorkspaceMembershipRole.membership_id,
            )
            .where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user_id,
            )
        )
        rank = result.scalar_one_or_none()
        return NO_RANK if rank is None else rank


async def _actor_platform_rank(session, user_id: str) -> int:
    """Session-scoped twin of get_effective_platform_rank() - reads the
    actor's rank inside the same session/transaction that goes on to check
    and perform a role mutation, instead of a separate, earlier round trip.
    Every grant/revoke/role-management function below used to read the
    actor's rank (and, where relevant, permissions) via a fully separate
    session *before* opening the one that does the actual check-and-write -
    a real, if narrow, TOCTOU window: another concurrent request could
    revoke the actor's senior role in between, and the stale rank would
    still be used to authorize this mutation."""
    result = await session.execute(
        select(func.min(Role.rank))
        .join(UserPlatformRole, UserPlatformRole.role_id == Role.id)
        .where(UserPlatformRole.user_id == user_id)
    )
    rank = result.scalar_one_or_none()
    return NO_RANK if rank is None else rank


async def _actor_platform_permission_keys(session, user_id: str) -> set[str]:
    """Session-scoped twin of get_platform_permissions() - see
    _actor_platform_rank()'s docstring for why this exists separately."""
    result = await session.execute(
        select(Permission.key)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserPlatformRole, UserPlatformRole.role_id == RolePermission.role_id)
        .where(UserPlatformRole.user_id == user_id)
    )
    return {row[0] for row in result.all()}


async def _actor_workspace_rank(session, user_id: str, workspace_id: str) -> int:
    """Session-scoped twin of get_effective_workspace_rank() - see
    _actor_platform_rank()'s docstring for why this exists separately."""
    result = await session.execute(
        select(func.min(Role.rank))
        .join(WorkspaceMembershipRole, WorkspaceMembershipRole.role_id == Role.id)
        .join(WorkspaceMembership, WorkspaceMembership.id == WorkspaceMembershipRole.membership_id)
        .where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
        )
    )
    rank = result.scalar_one_or_none()
    return NO_RANK if rank is None else rank


async def _actor_workspace_permission_keys(session, user_id: str, workspace_id: str) -> set[str]:
    """Session-scoped twin of get_workspace_permissions() - see
    _actor_platform_rank()'s docstring for why this exists separately."""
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


def _require_senior(actor_rank: int, target_rank: int) -> None:
    """The core hierarchy rule: an actor may only manage/grant a role whose
    rank is strictly greater (more junior) than their own - never a role at
    their own rank or above, even one they hold themselves. See Role's
    docstring (db/models.py) for why."""
    if actor_rank >= target_rank:
        raise ServiceError("You can't manage a role at or above your own rank", status_code=403)


async def require_outranks_user(session: AsyncSession, actor_id: str, target_user_id: str) -> None:
    """The rank rule applied to a person: an account can only be changed by
    someone strictly senior to the most senior platform role it holds."""
    actor_rank = await _actor_platform_rank(session, actor_id)
    target_rank = await _actor_platform_rank(session, target_user_id)
    if actor_rank >= target_rank:
        raise ServiceError("You can't manage a user at or above your own rank", status_code=403)


async def require_outranks_member(
    session: AsyncSession, actor_id: str, target_user_id: str, workspace_id: str
) -> None:
    """require_outranks_user() within one workspace."""
    actor_rank = await _actor_workspace_rank(session, actor_id, workspace_id)
    target_rank = await _actor_workspace_rank(session, target_user_id, workspace_id)
    if actor_rank >= target_rank:
        raise ServiceError("You can't remove a member at or above your own rank", status_code=403)


async def _held_workspace_role_ids(session: AsyncSession, user_id: str) -> set[str]:
    """Every workspace role the user holds in any live workspace."""
    result = await session.execute(
        select(WorkspaceMembershipRole.role_id)
        .join(WorkspaceMembership, WorkspaceMembership.id == WorkspaceMembershipRole.membership_id)
        .join(Workspace, Workspace.id == WorkspaceMembership.workspace_id)
        .where(WorkspaceMembership.user_id == user_id, Workspace.deleted_at.is_(None))
    )
    return set(result.scalars().all())


def _self_escalating_keys(
    scope: str, permission_keys: set[str], actor_platform_permissions: set[str], actor_holds_role: bool
) -> set[str]:
    """Which of these permissions the actor may not add to a role, because
    doing so could hand them power they don't have. A platform permission must
    already be theirs. Workspace permissions differ from one workspace to the
    next, so there the rule is that nobody extends a role they hold."""
    if scope == "platform":
        return permission_keys - actor_platform_permissions
    return permission_keys if actor_holds_role else set()


def _require_may_add(
    scope: str, permission_keys: set[str], actor_platform_permissions: set[str], actor_holds_role: bool
) -> None:
    blocked = _self_escalating_keys(scope, permission_keys, actor_platform_permissions, actor_holds_role)
    if not blocked:
        return
    if scope == "platform":
        message = f"You can't add permission(s) you don't hold yourself: {sorted(blocked)}"
    else:
        message = "You can't add permissions to a workspace role you hold yourself"
    raise ServiceError(message, status_code=403)


async def get_addable_permissions_by_role(actor_id: str) -> dict[str, list[str]]:
    """For each role id, the permissions this user may add to it - what
    set_role_permission() would accept, so the UI can offer exactly that.
    Empty for someone who can't manage roles."""
    async with async_session_factory() as session:
        actor_permissions = await _actor_platform_permission_keys(session, actor_id)
        if PLATFORM_ROLES_MANAGE not in actor_permissions:
            return {}
        actor_rank = await _actor_platform_rank(session, actor_id)
        held_role_ids = await _held_workspace_role_ids(session, actor_id)
        all_keys = (await session.execute(select(Permission.key))).scalars().all()
        roles = (await session.execute(select(Role))).scalars().all()

    addable: dict[str, list[str]] = {}
    for role in roles:
        if actor_rank >= role.rank:
            continue
        in_scope = {key for key in all_keys if key.startswith(f"{role.scope}.")}
        blocked = _self_escalating_keys(role.scope, in_scope, actor_permissions, role.id in held_role_ids)
        addable[role.id] = sorted(in_scope - blocked)
    return addable


async def _role_permission_keys(session, role_id: str) -> set[str]:
    result = await session.execute(
        select(Permission.key)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == role_id)
    )
    return {row[0] for row in result.all()}


def _require_actor_already_holds(
    actor_permissions: set[str], role_permission_keys: set[str], role_name: str
) -> None:
    """Closes a self-escalation gap the rank rule alone doesn't: rank governs
    *seniority* over a role, completely independent of what permissions that
    role actually carries (by design - see Role's docstring). Without this,
    a junior-ranked role holding e.g. platform.users.manage could grant a
    more senior-but-still-junior-to-the-actor role that carries a stronger
    permission the actor never held themselves - handing out power they
    don't have. An actor may only grant a role whose permissions are a
    subset of what they already hold."""
    missing = role_permission_keys - actor_permissions
    if missing:
        raise ServiceError(
            f"You can't grant {role_name!r} - it carries permission(s) you don't hold yourself: "
            f"{sorted(missing)}",
            status_code=403,
        )


async def get_platform_role_names(user_id: str) -> list[str]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Role.name)
            .join(UserPlatformRole, UserPlatformRole.role_id == Role.id)
            .where(UserPlatformRole.user_id == user_id)
        )
        return [row[0] for row in result.all()]


async def get_platform_ranks_for_users(user_ids: Sequence[str]) -> dict[str, int]:
    """Bulk form of get_effective_platform_rank(). Users holding no platform
    role are left out."""
    if not user_ids:
        return {}
    async with async_session_factory() as session:
        result = await session.execute(
            select(UserPlatformRole.user_id, func.min(Role.rank))
            .join(Role, Role.id == UserPlatformRole.role_id)
            .where(UserPlatformRole.user_id.in_(user_ids))
            .group_by(UserPlatformRole.user_id)
        )
        return {user_id: rank for user_id, rank in result.all()}


async def get_platform_role_names_for_users(user_ids: Sequence[str]) -> dict[str, list[str]]:
    """Bulk form of get_platform_role_names() - one query for every id in
    user_ids instead of one query per user. GET /admin/users (admin.py)
    used to call get_platform_role_names() once per listed user, an N+1
    query pattern that scaled with the number of users on the platform."""
    if not user_ids:
        return {}
    async with async_session_factory() as session:
        result = await session.execute(
            select(UserPlatformRole.user_id, Role.name)
            .join(Role, Role.id == UserPlatformRole.role_id)
            .where(UserPlatformRole.user_id.in_(user_ids))
        )
        roles_by_user: dict[str, list[str]] = defaultdict(list)
        for user_id, role_name in result.all():
            roles_by_user[user_id].append(role_name)
        return roles_by_user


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


async def bootstrap_grant_platform_role(target_user_id: str, role_name: str) -> None:
    """Grants a platform role with NO actor/rank check - deliberately not
    reachable via any HTTP endpoint. Under the strict rank rule, nobody -
    not even an existing rank-0 platform_admin - can ever grant a rank-0
    role to anyone via grant_platform_role(), including a second admin
    account, since that's "a role at your own rank." This is the sanctioned
    way to create the first platform_admin or add another one: call it
    directly from a script/shell, not through the API."""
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
                id=str(uuid.uuid4()), actor_id=None, target_user_id=target_user_id,
                workspace_id=None, role_name=role_name, action="granted",
            )
        )
        await session.commit()
    logger.warning(
        "Platform role bootstrap-granted (no rank check): role=%s target_user_id=%s",
        role_name, target_user_id,
    )


async def bootstrap_grant_workspace_role(
    membership_id: str, target_user_id: str, workspace_id: str, role_name: str
) -> None:
    """Same escape hatch as bootstrap_grant_platform_role(), for workspace-
    scoped roles - e.g. adding a second workspace_owner (rank 0) to an
    existing workspace, which grant_workspace_role() can never do once one
    owner already exists."""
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
                id=str(uuid.uuid4()), actor_id=None, target_user_id=target_user_id,
                workspace_id=workspace_id, role_name=role_name, action="granted",
            )
        )
        await session.commit()
    logger.warning(
        "Workspace role bootstrap-granted (no rank check): role=%s membership_id=%s workspace_id=%s",
        role_name, membership_id, workspace_id,
    )


async def grant_platform_role(actor_id: str, target_user_id: str, role_name: str) -> None:
    async with async_session_factory() as session:
        actor_rank = await _actor_platform_rank(session, actor_id)
        actor_permissions = await _actor_platform_permission_keys(session, actor_id)
        role = await _get_role(session, role_name, expected_scope="platform")
        _require_senior(actor_rank, role.rank)
        role_permission_keys = await _role_permission_keys(session, role.id)
        _require_actor_already_holds(actor_permissions, role_permission_keys, role_name)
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
        actor_rank = await _actor_platform_rank(session, actor_id)
        role = await _get_role(session, role_name, expected_scope="platform")
        _require_senior(actor_rank, role.rank)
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
        actor_rank = await _actor_workspace_rank(session, actor_id, workspace_id)
        actor_permissions = await _actor_workspace_permission_keys(session, actor_id, workspace_id)
        role = await _get_role(session, role_name, expected_scope="workspace")
        _require_senior(actor_rank, role.rank)
        role_permission_keys = await _role_permission_keys(session, role.id)
        _require_actor_already_holds(actor_permissions, role_permission_keys, role_name)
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
        actor_rank = await _actor_workspace_rank(session, actor_id, workspace_id)
        role = await _get_role(session, role_name, expected_scope="workspace")
        _require_senior(actor_rank, role.rank)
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


async def create_role(actor_id: str, name: str, scope: str, permission_keys: list[str], rank: int) -> Role:
    """Creates a role. Requires the actor's platform rank to be strictly
    senior to the new role's rank (can't create a peer or senior role),
    every permission key to actually belong to this scope (a
    "workspace"-scope role can't hold "platform.*" keys or vice versa - the
    bug that made an earlier hand-made "super_admin" role non-functional),
    and every platform permission to be one the actor holds."""
    if scope not in ("platform", "workspace"):
        raise ServiceError(f"Invalid scope: {scope!r} (must be 'platform' or 'workspace')", status_code=400)

    async with async_session_factory() as session:
        actor_rank = await _actor_platform_rank(session, actor_id)
        _require_senior(actor_rank, rank)

        existing = await session.execute(select(Role).where(Role.name == name))
        if existing.scalar_one_or_none() is not None:
            raise ServiceError(f"A role named {name!r} already exists", status_code=400)

        available_permissions = dict(
            (await session.execute(select(Permission.key, Permission.id))).all()
        )
        unknown_keys = [key for key in permission_keys if key not in available_permissions]
        if unknown_keys:
            raise ServiceError(f"Unknown permission key(s): {unknown_keys}", status_code=400)

        mismatched_keys = [key for key in permission_keys if not key.startswith(f"{scope}.")]
        if mismatched_keys:
            raise ServiceError(
                f"Permission key(s) don't match this role's scope ({scope!r}): {mismatched_keys}",
                status_code=400,
            )
        actor_permissions = await _actor_platform_permission_keys(session, actor_id)
        # Nobody holds a role that doesn't exist yet.
        _require_may_add(scope, set(permission_keys), actor_permissions, actor_holds_role=False)

        role = Role(id=str(uuid.uuid4()), name=name, scope=scope, rank=rank, is_system=False)
        session.add(role)
        await session.flush()
        for key in permission_keys:
            session.add(RolePermission(role_id=role.id, permission_id=available_permissions[key]))
        await session.commit()
        await session.refresh(role)
    logger.info(
        "Custom role created: name=%s scope=%s rank=%s permissions=%s", name, scope, rank, permission_keys
    )
    return role


async def update_role(actor_id: str, role_id: str, name: str | None = None, rank: int | None = None) -> Role:
    """Renames and/or re-ranks a role. Requires the actor to be strictly
    senior to the role's *current* rank, and - if changing it - strictly
    senior to its *new* rank too (can't promote a role to a rank you don't
    have authority to reach)."""
    async with async_session_factory() as session:
        actor_rank = await _actor_platform_rank(session, actor_id)
        role = await session.get(Role, role_id)
        if role is None:
            raise ServiceError("Role not found", status_code=404)
        _require_senior(actor_rank, role.rank)

        if rank is not None:
            _require_senior(actor_rank, rank)
            role.rank = rank
        if name is not None:
            existing = await session.execute(select(Role).where(Role.name == name, Role.id != role_id))
            if existing.scalar_one_or_none() is not None:
                raise ServiceError(f"A role named {name!r} already exists", status_code=400)
            role.name = name

        await session.commit()
        await session.refresh(role)
    logger.info("Role updated: id=%s name=%s rank=%s", role_id, role.name, role.rank)
    return role


async def delete_role(actor_id: str, role_id: str) -> None:
    """Deletes any role, including built-in seeded ones - full control over
    roles is intentional here, not just custom ones. Requires the actor's
    platform rank to be strictly senior to the role's rank - since nobody
    can hold a rank below 0, a rank-0 role becomes permanently undeletable
    via the API once assigned, by design (see Role's docstring in
    db/models.py). Every existing grant of the deleted role
    (UserPlatformRole/WorkspaceMembershipRole/RolePermission rows) cascades
    via each table's ON DELETE CASCADE foreign key to roles.id - anyone
    holding it simply loses it, no separate cleanup needed here.

    Deleting a seeded role that services/workspaces.py looks up by name
    (workspace_owner, workspace_member) will make create_workspace()/
    add_member() fail with "Role not seeded" until the app's next restart,
    when seed_rbac_defaults() recreates it - a deliberate consequence of
    full control, not a bug to guard against here."""
    async with async_session_factory() as session:
        actor_rank = await _actor_platform_rank(session, actor_id)
        role = await session.get(Role, role_id)
        if role is None:
            raise ServiceError("Role not found", status_code=404)
        _require_senior(actor_rank, role.rank)
        role_name = role.name
        await session.delete(role)
        await session.commit()
    logger.info("Role deleted: id=%s name=%s", role_id, role_name)


async def set_role_permission(actor_id: str, role_id: str, permission_key: str, grant: bool) -> None:
    """Adds or removes a single permission from a role - works on seeded
    roles too (is_system doesn't gate it), so e.g. platform_admin's
    permission set can itself be tuned by anyone senior enough. Granting (not
    revoking) also requires the permission key to match the role's own scope
    - see create_role()'s docstring for why - and not to escalate the actor's
    own power (_self_escalating_keys())."""
    async with async_session_factory() as session:
        actor_rank = await _actor_platform_rank(session, actor_id)
        role = await session.get(Role, role_id)
        if role is None:
            raise ServiceError("Role not found", status_code=404)
        _require_senior(actor_rank, role.rank)

        permission = (
            await session.execute(select(Permission).where(Permission.key == permission_key))
        ).scalar_one_or_none()
        if permission is None:
            raise ServiceError(f"Unknown permission key: {permission_key!r}", status_code=400)
        if grant and not permission_key.startswith(f"{role.scope}."):
            raise ServiceError(
                f"Permission {permission_key!r} doesn't match this role's scope ({role.scope!r})",
                status_code=400,
            )

        existing = await session.execute(
            select(RolePermission).where(
                RolePermission.role_id == role_id, RolePermission.permission_id == permission.id
            )
        )
        grant_row = existing.scalar_one_or_none()
        if grant and grant_row is None:
            _require_may_add(
                role.scope,
                {permission_key},
                await _actor_platform_permission_keys(session, actor_id),
                role_id in await _held_workspace_role_ids(session, actor_id),
            )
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
