from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.core.exceptions import ServiceError
from app.db.models import Role, User, Workspace, WorkspaceMembership, WorkspaceMembershipRole
from app.db.session import async_session_factory
from app.services.permissions import require_outranks_member

logger = logging.getLogger(__name__)


async def _seeded_role_id(session, name: str) -> str:
    result = await session.execute(select(Role.id).where(Role.name == name))
    role_id = result.scalar_one_or_none()
    if role_id is None:
        # Should never happen outside a broken deploy - seed_rbac_defaults()
        # runs before the app serves any requests. Not a user-facing error.
        raise ServiceError(f"Role not seeded: {name!r}", status_code=500)
    return role_id


async def create_workspace(name: str, owner_user_id: str) -> Workspace:
    workspace = Workspace(id=str(uuid.uuid4()), name=name, created_by=owner_user_id)
    membership = WorkspaceMembership(
        id=str(uuid.uuid4()), workspace_id=workspace.id, user_id=owner_user_id
    )
    async with async_session_factory() as session:
        owner_role_id = await _seeded_role_id(session, "workspace_owner")
        session.add(workspace)
        session.add(membership)
        await session.flush()
        session.add(WorkspaceMembershipRole(membership_id=membership.id, role_id=owner_role_id))
        await session.commit()
        await session.refresh(workspace)
    logger.info(
        "Workspace created: id=%s name=%r owner_user_id=%s", workspace.id, name, owner_user_id
    )
    return workspace


async def create_personal_workspace(user_id: str) -> Workspace:
    return await create_workspace("Personal", user_id)


async def get_workspace(workspace_id: str) -> Workspace | None:
    async with async_session_factory() as session:
        return await session.get(Workspace, workspace_id)


async def list_workspaces_for_user(user_id: str) -> list[Workspace]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Workspace)
            .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
            .where(WorkspaceMembership.user_id == user_id, Workspace.deleted_at.is_(None))
            .order_by(Workspace.created_at.asc())
        )
        return list(result.scalars().all())


async def list_all_workspaces_with_member_counts() -> list[tuple[Workspace, int]]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Workspace, func.count(WorkspaceMembership.id))
            .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
            .where(Workspace.deleted_at.is_(None))
            .group_by(Workspace.id)
            .order_by(Workspace.created_at.asc())
        )
        return [(workspace, count) for workspace, count in result.all()]


async def get_membership(workspace_id: str, user_id: str) -> WorkspaceMembership | None:
    # Joined against Workspace so a deleted workspace's memberships stop
    # granting access, without needing every caller to check separately.
    async with async_session_factory() as session:
        result = await session.execute(
            select(WorkspaceMembership)
            .join(Workspace, Workspace.id == WorkspaceMembership.workspace_id)
            .where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user_id,
                Workspace.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none()


async def is_member(workspace_id: str, user_id: str) -> bool:
    return await get_membership(workspace_id, user_id) is not None


async def list_members(workspace_id: str) -> list[tuple[User, WorkspaceMembership, list[str]]]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(User, WorkspaceMembership)
            .join(WorkspaceMembership, WorkspaceMembership.user_id == User.id)
            .where(WorkspaceMembership.workspace_id == workspace_id)
            .order_by(WorkspaceMembership.created_at.asc())
        )
        rows = result.all()

        # One query for every member's roles, not one query per member (the
        # old version queried role_result inside this loop - an N+1 that
        # scaled with workspace size).
        membership_ids = [membership.id for _, membership in rows]
        roles_by_membership: dict[str, list[str]] = defaultdict(list)
        if membership_ids:
            role_result = await session.execute(
                select(WorkspaceMembershipRole.membership_id, Role.name)
                .join(Role, Role.id == WorkspaceMembershipRole.role_id)
                .where(WorkspaceMembershipRole.membership_id.in_(membership_ids))
            )
            for membership_id, role_name in role_result.all():
                roles_by_membership[membership_id].append(role_name)

        return [
            (user, membership, roles_by_membership.get(membership.id, []))
            for user, membership in rows
        ]


async def add_member(workspace_id: str, email: str) -> WorkspaceMembership:
    async with async_session_factory() as session:
        member_role_id = await _seeded_role_id(session, "workspace_member")

        user_result = await session.execute(select(User).where(User.email == email))
        user = user_result.scalar_one_or_none()
        if user is None:
            logger.warning(
                "Add member failed: no user with email %s (workspace_id=%s)", email, workspace_id
            )
            raise ServiceError("No user with that email", status_code=404)

        existing = await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user.id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            logger.warning(
                "Add member failed: user %s already a member of workspace_id=%s", email, workspace_id
            )
            raise ServiceError("User is already a member of this workspace", status_code=409)

        membership = WorkspaceMembership(id=str(uuid.uuid4()), workspace_id=workspace_id, user_id=user.id)
        session.add(membership)
        await session.flush()
        session.add(WorkspaceMembershipRole(membership_id=membership.id, role_id=member_role_id))
        await session.commit()
        await session.refresh(membership)
    logger.info("Member added: workspace_id=%s user_id=%s email=%s", workspace_id, user.id, email)
    return membership


async def remove_member(actor_id: str, workspace_id: str, user_id: str) -> None:
    """Removing someone else requires outranking them; leaving doesn't."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user_id,
            )
        )
        membership = result.scalar_one_or_none()
        if membership is None:
            logger.info(
                "Remove member no-op: user_id=%s not a member of workspace_id=%s", user_id, workspace_id
            )
            return
        if actor_id != user_id:
            await require_outranks_member(session, actor_id, user_id, workspace_id)

        # Block removing the last member holding this workspace's most
        # senior currently-held rank - otherwise nobody would be left able
        # to manage the workspace (grant roles, rename it, remove other
        # members), an unrecoverable lockout. Rank-based rather than tied to
        # the "workspace_owner" role name specifically, since any role can
        # be renamed/re-ranked/replaced by a custom one - see Role's
        # docstring (db/models.py).
        ranks_result = await session.execute(
            select(WorkspaceMembershipRole.membership_id, Role.rank)
            .join(Role, Role.id == WorkspaceMembershipRole.role_id)
            .join(WorkspaceMembership, WorkspaceMembership.id == WorkspaceMembershipRole.membership_id)
            .where(WorkspaceMembership.workspace_id == workspace_id)
        )
        rank_by_membership: dict[str, int] = {}
        for membership_id, rank in ranks_result.all():
            rank_by_membership[membership_id] = min(rank, rank_by_membership.get(membership_id, rank))

        member_rank = rank_by_membership.get(membership.id)
        if member_rank is not None:
            min_workspace_rank = min(rank_by_membership.values())
            holders_at_min_rank = sum(1 for r in rank_by_membership.values() if r == min_workspace_rank)
            if member_rank == min_workspace_rank and holders_at_min_rank <= 1:
                raise ServiceError(
                    "Can't remove the last member holding this workspace's most senior role",
                    status_code=409,
                )

        # WorkspaceMembershipRole rows cascade-delete via their FK.
        await session.delete(membership)
        await session.commit()
    logger.info("Member removed: workspace_id=%s user_id=%s", workspace_id, user_id)


async def rename_workspace(workspace_id: str, name: str) -> Workspace:
    async with async_session_factory() as session:
        workspace = await session.get(Workspace, workspace_id)
        if workspace is None:
            raise ServiceError("Workspace not found", status_code=404)
        workspace.name = name
        await session.commit()
        await session.refresh(workspace)
    logger.info("Workspace renamed: id=%s name=%r", workspace_id, name)
    return workspace


async def delete_workspace(workspace_id: str) -> None:
    """Soft-deletes the workspace row itself. Does NOT cascade to its
    conversations/documents - that orchestration lives in the DELETE
    /workspaces/{id} endpoint (api/v1/endpoints/workspaces.py), which already
    imports services.conversations and services.documents; doing it here
    would create a circular import (documents.py imports is_member from this
    module). Idempotent."""
    async with async_session_factory() as session:
        workspace = await session.get(Workspace, workspace_id)
        if workspace is None or workspace.deleted_at is not None:
            return
        workspace.deleted_at = datetime.now(UTC)
        await session.commit()
    logger.info("Workspace deleted: id=%s", workspace_id)
