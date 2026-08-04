from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_admin_user
from app.core.responses import success_response
from app.db.models import User
from app.schemas.admin import AdminUserResponse, AdminWorkspaceResponse, UpdateUserRequest
from app.schemas.response import APIResponse
from app.services.users import list_all_users, update_user
from app.services.workspaces import list_all_workspaces_with_member_counts

router = APIRouter(prefix="/admin")


@router.get(
    "/users",
    response_model=APIResponse[list[AdminUserResponse]],
    summary="List all users (platform admin only)",
)
async def list_users(
    _: User = Depends(get_current_admin_user),
) -> APIResponse[list[AdminUserResponse]]:
    users = await list_all_users()
    return success_response(
        data=[AdminUserResponse.model_validate(u) for u in users], message="Users retrieved"
    )


@router.patch(
    "/users/{user_id}",
    response_model=APIResponse[AdminUserResponse],
    summary="Promote/demote or activate/deactivate a user (platform admin only)",
)
async def patch_user(
    user_id: str, payload: UpdateUserRequest, _: User = Depends(get_current_admin_user)
) -> APIResponse[AdminUserResponse]:
    user = await update_user(user_id, role=payload.role, is_active=payload.is_active)
    return success_response(data=AdminUserResponse.model_validate(user), message="User updated")


@router.get(
    "/workspaces",
    response_model=APIResponse[list[AdminWorkspaceResponse]],
    summary="List all workspaces platform-wide (platform admin only)",
)
async def list_workspaces(
    _: User = Depends(get_current_admin_user),
) -> APIResponse[list[AdminWorkspaceResponse]]:
    workspaces = await list_all_workspaces_with_member_counts()
    return success_response(
        data=[
            AdminWorkspaceResponse(
                id=workspace.id, name=workspace.name, created_by=workspace.created_by,
                member_count=count, created_at=workspace.created_at,
            )
            for workspace, count in workspaces
        ],
        message="Workspaces retrieved",
    )
