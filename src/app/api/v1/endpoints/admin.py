from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user, require_platform_permission
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.db.models import User
from app.schemas.admin import (
    AdminUserResponse,
    AdminWorkspaceResponse,
    CreateRoleRequest,
    PermissionResponse,
    RagSettingsResponse,
    RoleChangeAuditResponse,
    RoleResponse,
    UpdateRagSettingsRequest,
    UpdateRolePermissionRequest,
    UpdateRoleRequest,
    UpdateUserRequest,
    UpdateUserRoleRequest,
)
from app.schemas.response import APIResponse
from app.services.permissions import (
    PLATFORM_RAG_SETTINGS_MANAGE,
    PLATFORM_ROLES_MANAGE,
    PLATFORM_USERS_MANAGE,
    PLATFORM_WORKSPACES_VIEW_ALL,
    create_role,
    delete_role,
    get_platform_role_names,
    get_platform_role_names_for_users,
    grant_platform_role,
    list_all_permissions,
    list_all_roles,
    list_role_change_audit,
    revoke_platform_role,
    set_role_permission,
    update_role,
)
from app.services.rag_settings import get_settings_row, update_runtime_settings
from app.services.users import get_user_by_id, list_all_users, update_user
from app.services.workspaces import list_all_workspaces_with_member_counts

router = APIRouter(prefix="/admin")


def _to_admin_user_response(user: User, roles: list[str]) -> AdminUserResponse:
    return AdminUserResponse(
        id=user.id, email=user.email, roles=roles, is_active=user.is_active, created_at=user.created_at,
    )


@router.get(
    "/users",
    response_model=APIResponse[list[AdminUserResponse]],
    summary="List all users (requires platform.users.manage)",
)
async def list_users(
    _: User = Depends(require_platform_permission(PLATFORM_USERS_MANAGE)),
) -> APIResponse[list[AdminUserResponse]]:
    users = await list_all_users()
    # One query for every listed user's roles, not one query per user - see
    # get_platform_role_names_for_users()'s docstring.
    roles_by_user = await get_platform_role_names_for_users([u.id for u in users])
    return success_response(
        data=[_to_admin_user_response(u, roles_by_user.get(u.id, [])) for u in users],
        message="Users retrieved",
    )


@router.patch(
    "/users/{user_id}",
    response_model=APIResponse[AdminUserResponse],
    summary="Activate/deactivate a user (requires platform.users.manage)",
)
async def patch_user(
    user_id: str,
    payload: UpdateUserRequest,
    _: User = Depends(require_platform_permission(PLATFORM_USERS_MANAGE)),
) -> APIResponse[AdminUserResponse]:
    user = await update_user(user_id, is_active=payload.is_active)
    roles = await get_platform_role_names(user.id)
    return success_response(data=_to_admin_user_response(user, roles), message="User updated")


@router.patch(
    "/users/{user_id}/role",
    response_model=APIResponse[AdminUserResponse],
    summary="Grant or revoke a platform role for a user (requires platform.users.manage)",
)
async def patch_user_role(
    user_id: str,
    payload: UpdateUserRoleRequest,
    admin: User = Depends(require_platform_permission(PLATFORM_USERS_MANAGE)),
) -> APIResponse[AdminUserResponse]:
    if payload.grant:
        await grant_platform_role(admin.id, user_id, payload.role)
    else:
        await revoke_platform_role(admin.id, user_id, payload.role)
    user = await get_user_by_id(user_id)
    if user is None:
        raise ServiceError("User not found", status_code=404)
    roles = await get_platform_role_names(user.id)
    return success_response(data=_to_admin_user_response(user, roles), message="User role updated")


@router.get(
    "/workspaces",
    response_model=APIResponse[list[AdminWorkspaceResponse]],
    summary="List all workspaces platform-wide (requires platform.workspaces.view_all)",
)
async def list_workspaces(
    _: User = Depends(require_platform_permission(PLATFORM_WORKSPACES_VIEW_ALL)),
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
    summary=(
        "Get the currently active LLM/chunking/embedding/reranker configuration "
        "(requires platform.rag_settings.manage)"
    ),
)
async def get_rag_settings(
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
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
        "no restart required (requires platform.rag_settings.manage)"
    ),
)
async def patch_rag_settings(
    payload: UpdateRagSettingsRequest,
    admin: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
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


@router.get(
    "/audit-log",
    response_model=APIResponse[list[RoleChangeAuditResponse]],
    summary="List recent role grants/revokes (requires platform.users.manage)",
)
async def get_audit_log(
    _: User = Depends(require_platform_permission(PLATFORM_USERS_MANAGE)),
) -> APIResponse[list[RoleChangeAuditResponse]]:
    entries = await list_role_change_audit()
    return success_response(
        data=[RoleChangeAuditResponse.model_validate(e) for e in entries],
        message="Audit log retrieved",
    )


@router.get(
    "/permissions",
    response_model=APIResponse[list[PermissionResponse]],
    summary="List every grantable permission (any authenticated user - read-only, see /roles)",
)
async def list_permissions(
    _: User = Depends(get_current_user),
) -> APIResponse[list[PermissionResponse]]:
    permissions = await list_all_permissions()
    return success_response(
        data=[PermissionResponse.model_validate(p) for p in permissions],
        message="Permissions retrieved",
    )


@router.get(
    "/roles",
    response_model=APIResponse[list[RoleResponse]],
    summary=(
        "List every role, seeded and custom, with its permissions (any authenticated user - "
        "read-only; e.g. a workspace owner needs this to see assignable workspace roles even "
        "without platform.roles.manage, which only gates creating/deleting/editing roles)"
    ),
)
async def list_roles(
    _: User = Depends(get_current_user),
) -> APIResponse[list[RoleResponse]]:
    roles = await list_all_roles()
    return success_response(
        data=[
            RoleResponse(
                id=role.id, name=role.name, scope=role.scope, rank=role.rank,
                is_system=role.is_system, permissions=permission_keys,
            )
            for role, permission_keys in roles
        ],
        message="Roles retrieved",
    )


@router.post(
    "/roles",
    response_model=APIResponse[RoleResponse],
    summary=(
        "Create a custom role with a chosen set of permissions and rank (requires "
        "platform.roles.manage; the new role's rank must be strictly more junior than yours)"
    ),
)
async def create_new_role(
    payload: CreateRoleRequest,
    admin: User = Depends(require_platform_permission(PLATFORM_ROLES_MANAGE)),
) -> APIResponse[RoleResponse]:
    role = await create_role(admin.id, payload.name, payload.scope, payload.permissions, payload.rank)
    return success_response(
        data=RoleResponse(
            id=role.id, name=role.name, scope=role.scope, rank=role.rank,
            is_system=role.is_system, permissions=payload.permissions,
        ),
        message="Role created",
    )


@router.patch(
    "/roles/{role_id}",
    response_model=APIResponse[RoleResponse],
    summary=(
        "Rename and/or re-rank a role (requires platform.roles.manage; you must be strictly "
        "senior to both the role's current and, if changing it, new rank)"
    ),
)
async def patch_role(
    role_id: str,
    payload: UpdateRoleRequest,
    admin: User = Depends(require_platform_permission(PLATFORM_ROLES_MANAGE)),
) -> APIResponse[RoleResponse]:
    role = await update_role(admin.id, role_id, name=payload.name, rank=payload.rank)
    roles = await list_all_roles()
    permission_keys = next((perms for r, perms in roles if r.id == role.id), [])
    return success_response(
        data=RoleResponse(
            id=role.id, name=role.name, scope=role.scope, rank=role.rank,
            is_system=role.is_system, permissions=permission_keys,
        ),
        message="Role updated",
    )


@router.delete(
    "/roles/{role_id}",
    response_model=APIResponse[None],
    summary=(
        "Delete a role, including built-in ones (requires platform.roles.manage; you must be "
        "strictly senior to the role's rank - a rank-0 role can never be deleted this way)"
    ),
)
async def delete_role_endpoint(
    role_id: str,
    admin: User = Depends(require_platform_permission(PLATFORM_ROLES_MANAGE)),
) -> APIResponse[None]:
    await delete_role(admin.id, role_id)
    return success_response(data=None, message="Role deleted")


@router.patch(
    "/roles/{role_id}/permissions",
    response_model=APIResponse[None],
    summary=(
        "Add or remove a permission from a role (requires platform.roles.manage and being "
        "strictly senior to the role's rank)"
    ),
)
async def patch_role_permission(
    role_id: str,
    payload: UpdateRolePermissionRequest,
    admin: User = Depends(require_platform_permission(PLATFORM_ROLES_MANAGE)),
) -> APIResponse[None]:
    await set_role_permission(admin.id, role_id, payload.permission, payload.grant)
    return success_response(data=None, message="Role permissions updated")
