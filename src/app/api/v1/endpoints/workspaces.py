from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.db.models import User
from app.schemas.response import APIResponse
from app.schemas.workspace import (
    AddMemberRequest,
    MembershipResponse,
    UpdateMembershipRoleRequest,
    WorkspaceCreate,
    WorkspaceResponse,
    WorkspaceUpdate,
)
from app.services.conversations import delete_conversation, list_conversation_ids_for_workspace
from app.services.documents import delete_document, list_all_documents_for_workspace
from app.services.permissions import (
    NO_RANK,
    WORKSPACE_MANAGE,
    WORKSPACE_MEMBERS_MANAGE,
    get_effective_workspace_rank,
    get_workspace_permissions,
    grant_workspace_role,
    revoke_workspace_role,
    user_has_workspace_permission,
)
from app.services.workspaces import (
    add_member,
    create_workspace,
    delete_workspace,
    get_membership,
    list_members,
    list_workspaces_for_user,
    remove_member,
    rename_workspace,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/workspaces",
    response_model=APIResponse[WorkspaceResponse],
    summary="Create a workspace (creator becomes owner)",
)
async def create_new_workspace(
    payload: WorkspaceCreate, user: User = Depends(get_current_user)
) -> APIResponse[WorkspaceResponse]:
    workspace = await create_workspace(payload.name, user.id)
    return success_response(
        data=WorkspaceResponse.model_validate(workspace), message="Workspace created"
    )


@router.get(
    "/workspaces",
    response_model=APIResponse[list[WorkspaceResponse]],
    summary="List the current user's workspaces",
)
async def list_my_workspaces(
    user: User = Depends(get_current_user),
) -> APIResponse[list[WorkspaceResponse]]:
    workspaces = await list_workspaces_for_user(user.id)
    return success_response(
        data=[WorkspaceResponse.model_validate(w) for w in workspaces],
        message="Workspaces retrieved",
    )


@router.patch(
    "/workspaces/{workspace_id}",
    response_model=APIResponse[WorkspaceResponse],
    summary="Rename a workspace (requires workspace.manage)",
)
async def patch_workspace(
    workspace_id: str, payload: WorkspaceUpdate, user: User = Depends(get_current_user)
) -> APIResponse[WorkspaceResponse]:
    if await get_membership(workspace_id, user.id) is None:
        raise ServiceError("Workspace not found", status_code=404)
    if not await user_has_workspace_permission(user.id, workspace_id, WORKSPACE_MANAGE):
        raise ServiceError("You don't have permission to manage this workspace", status_code=403)

    workspace = await rename_workspace(workspace_id, payload.name)
    return success_response(data=WorkspaceResponse.model_validate(workspace), message="Workspace renamed")


@router.delete(
    "/workspaces/{workspace_id}",
    response_model=APIResponse[None],
    summary="Delete a workspace and everything in it (requires workspace.manage)",
)
async def delete_workspace_endpoint(
    workspace_id: str, user: User = Depends(get_current_user)
) -> APIResponse[None]:
    if await get_membership(workspace_id, user.id) is None:
        raise ServiceError("Workspace not found", status_code=404)
    if not await user_has_workspace_permission(user.id, workspace_id, WORKSPACE_MANAGE):
        raise ServiceError("You don't have permission to manage this workspace", status_code=403)

    # Cascade: every conversation (which itself cascades to its own scoped
    # documents), then any remaining workspace-shared documents, then the
    # workspace row itself. delete_document()/delete_conversation() are both
    # idempotent, so overlap between these two passes is harmless.
    conversation_ids = await list_conversation_ids_for_workspace(workspace_id)
    for conversation_id in conversation_ids:
        await delete_conversation(conversation_id)

    documents = await list_all_documents_for_workspace(workspace_id)
    for document in documents:
        await delete_document(document.id)

    await delete_workspace(workspace_id)
    logger.warning(
        "Workspace deleted: id=%s by user_id=%s (cascaded %d conversation(s), %d document(s))",
        workspace_id, user.id, len(conversation_ids), len(documents),
    )
    return success_response(data=None, message="Workspace deleted")


@router.get(
    "/workspaces/{workspace_id}/members",
    response_model=APIResponse[list[MembershipResponse]],
    summary="List a workspace's members",
)
async def list_workspace_members(
    workspace_id: str, user: User = Depends(get_current_user)
) -> APIResponse[list[MembershipResponse]]:
    if await get_membership(workspace_id, user.id) is None:
        raise ServiceError("Workspace not found", status_code=404)

    members = await list_members(workspace_id)
    responses = []
    for member, membership, roles in members:
        permissions = await get_workspace_permissions(member.id, workspace_id)
        rank = await get_effective_workspace_rank(member.id, workspace_id)
        responses.append(
            MembershipResponse(
                user_id=member.id, email=member.email, roles=roles,
                permissions=sorted(permissions), workspace_rank=None if rank == NO_RANK else rank,
                created_at=membership.created_at,
            )
        )
    return success_response(data=responses, message="Members retrieved")


@router.post(
    "/workspaces/{workspace_id}/members",
    response_model=APIResponse[MembershipResponse],
    summary="Add a member to a workspace (requires workspace.members.manage)",
)
async def add_workspace_member(
    workspace_id: str, payload: AddMemberRequest, user: User = Depends(get_current_user)
) -> APIResponse[MembershipResponse]:
    if await get_membership(workspace_id, user.id) is None:
        raise ServiceError("Workspace not found", status_code=404)
    if not await user_has_workspace_permission(user.id, workspace_id, WORKSPACE_MEMBERS_MANAGE):
        raise ServiceError("You don't have permission to manage members in this workspace", status_code=403)

    membership = await add_member(workspace_id, payload.email)
    permissions = await get_workspace_permissions(membership.user_id, workspace_id)
    rank = await get_effective_workspace_rank(membership.user_id, workspace_id)
    return success_response(
        data=MembershipResponse(
            user_id=membership.user_id, email=payload.email, roles=["workspace_member"],
            permissions=sorted(permissions), workspace_rank=None if rank == NO_RANK else rank,
            created_at=membership.created_at,
        ),
        message="Member added",
    )


@router.delete(
    "/workspaces/{workspace_id}/members/{target_user_id}",
    response_model=APIResponse[None],
    summary=(
        "Remove a member from a workspace (requires workspace.members.manage and a more senior "
        "rank than theirs, or self)"
    ),
)
async def remove_workspace_member(
    workspace_id: str, target_user_id: str, user: User = Depends(get_current_user)
) -> APIResponse[None]:
    if await get_membership(workspace_id, user.id) is None:
        raise ServiceError("Workspace not found", status_code=404)
    if target_user_id != user.id and not await user_has_workspace_permission(
        user.id, workspace_id, WORKSPACE_MEMBERS_MANAGE
    ):
        raise ServiceError("You don't have permission to manage members in this workspace", status_code=403)

    await remove_member(user.id, workspace_id, target_user_id)
    return success_response(data=None, message="Member removed")


@router.patch(
    "/workspaces/{workspace_id}/members/{target_user_id}/role",
    response_model=APIResponse[None],
    summary="Grant or revoke a workspace role for a member (requires workspace.members.manage)",
)
async def update_workspace_member_role(
    workspace_id: str,
    target_user_id: str,
    payload: UpdateMembershipRoleRequest,
    user: User = Depends(get_current_user),
) -> APIResponse[None]:
    if await get_membership(workspace_id, user.id) is None:
        raise ServiceError("Workspace not found", status_code=404)
    if not await user_has_workspace_permission(user.id, workspace_id, WORKSPACE_MEMBERS_MANAGE):
        raise ServiceError("You don't have permission to manage members in this workspace", status_code=403)

    target_membership = await get_membership(workspace_id, target_user_id)
    if target_membership is None:
        raise ServiceError("That user is not a member of this workspace", status_code=404)

    if payload.grant:
        await grant_workspace_role(user.id, target_membership.id, target_user_id, workspace_id, payload.role)
    else:
        await revoke_workspace_role(user.id, target_membership.id, target_user_id, workspace_id, payload.role)
    return success_response(data=None, message="Member role updated")
