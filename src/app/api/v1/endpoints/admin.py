from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_admin_user
from app.core.responses import success_response
from app.db.models import User
from app.schemas.admin import (
    AdminUserResponse,
    AdminWorkspaceResponse,
    RagSettingsResponse,
    UpdateRagSettingsRequest,
    UpdateUserRequest,
)
from app.schemas.response import APIResponse
from app.services.rag_settings import get_settings_row, update_runtime_settings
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


@router.get(
    "/rag-settings",
    response_model=APIResponse[RagSettingsResponse],
    summary="Get the currently active LLM/chunking/embedding/reranker configuration (platform admin only)",
)
async def get_rag_settings(
    _: User = Depends(get_current_admin_user),
) -> APIResponse[RagSettingsResponse]:
    row = await get_settings_row()
    return success_response(
        data=RagSettingsResponse.model_validate(row, from_attributes=True),
        message="RAG settings retrieved",
    )


@router.patch(
    "/rag-settings",
    response_model=APIResponse[RagSettingsResponse],
    summary=(
        "Change the active LLM/chunking/embedding/reranker configuration at runtime, "
        "no restart required (platform admin only)"
    ),
)
async def patch_rag_settings(
    payload: UpdateRagSettingsRequest, admin: User = Depends(get_current_admin_user)
) -> APIResponse[RagSettingsResponse]:
    row = await update_runtime_settings(admin.id, **payload.model_dump())
    warning = (
        "embedding_provider changed - existing documents were embedded with a different "
        "model/dimensionality and won't match new queries until re-ingested."
        if payload.embedding_provider is not None
        else None
    )
    response = RagSettingsResponse.model_validate(row, from_attributes=True)
    response.warning = warning
    return success_response(data=response, message="RAG settings updated")
