from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.db.models import User
from app.schemas.response import APIResponse
from app.schemas.workspace import (
    AddMemberRequest,
    MembershipResponse,
    WorkspaceCreate,
    WorkspaceResponse,
)
from app.services.workspaces import (
    add_member,
    create_workspace,
    get_membership,
    list_members,
    list_workspaces_for_user,
    remove_member,
)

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
    return success_response(
        data=[
            MembershipResponse(
                user_id=member.id, email=member.email, role=membership.role,
                created_at=membership.created_at,
            )
            for member, membership in members
        ],
        message="Members retrieved",
    )


@router.post(
    "/workspaces/{workspace_id}/members",
    response_model=APIResponse[MembershipResponse],
    summary="Add a member to a workspace (owner only)",
)
async def add_workspace_member(
    workspace_id: str, payload: AddMemberRequest, user: User = Depends(get_current_user)
) -> APIResponse[MembershipResponse]:
    caller_membership = await get_membership(workspace_id, user.id)
    if caller_membership is None:
        raise ServiceError("Workspace not found", status_code=404)
    if caller_membership.role != "owner":
        raise ServiceError("Only the workspace owner can add members", status_code=403)

    membership = await add_member(workspace_id, payload.email)
    return success_response(
        data=MembershipResponse(
            user_id=membership.user_id, email=payload.email, role=membership.role,
            created_at=membership.created_at,
        ),
        message="Member added",
    )


@router.delete(
    "/workspaces/{workspace_id}/members/{target_user_id}",
    response_model=APIResponse[None],
    summary="Remove a member from a workspace (owner, or self)",
)
async def remove_workspace_member(
    workspace_id: str, target_user_id: str, user: User = Depends(get_current_user)
) -> APIResponse[None]:
    caller_membership = await get_membership(workspace_id, user.id)
    if caller_membership is None:
        raise ServiceError("Workspace not found", status_code=404)
    if caller_membership.role != "owner" and target_user_id != user.id:
        raise ServiceError("Only the workspace owner can remove other members", status_code=403)

    await remove_member(workspace_id, target_user_id)
    return success_response(data=None, message="Member removed")
