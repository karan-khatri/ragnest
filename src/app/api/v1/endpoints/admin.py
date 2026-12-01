from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_user, require_platform_permission
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.db.models import Role, User
from app.schemas.admin import (
    AdminUserResponse,
    AdminWorkspaceResponse,
    CreateModelProviderRequest,
    CreatePromptTemplateRequest,
    CreateRoleRequest,
    LLMCallResponse,
    ModelProviderResponse,
    PermissionResponse,
    PromptTemplateResponse,
    RagSettingsResponse,
    RebuildIndexStatusResponse,
    RoleChangeAuditResponse,
    RoleResponse,
    UpdateModelProviderRequest,
    UpdateRagSettingsRequest,
    UpdateRolePermissionRequest,
    UpdateRoleRequest,
    UpdateUserRequest,
    UpdateUserRoleRequest,
)
from app.schemas.monitoring import MonitoringSummary
from app.schemas.response import APIResponse
from app.services.llm_calls import list_llm_calls
from app.services.monitoring import summarise
from app.services.permissions import (
    PLATFORM_RAG_SETTINGS_MANAGE,
    PLATFORM_ROLES_MANAGE,
    PLATFORM_USERS_MANAGE,
    PLATFORM_WORKSPACES_VIEW_ALL,
    create_role,
    delete_role,
    get_addable_permissions_by_role,
    get_platform_ranks_for_users,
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
from app.services.rag_settings import (
    PipelineDetail,
    create_model_provider,
    create_prompt_template,
    delete_model_provider,
    find_active_pipeline_detail,
    get_active_pipeline_detail,
    list_model_providers,
    list_prompt_templates,
    update_model_provider,
    update_runtime_settings,
)
from app.services.reindex import get_rebuild_status, start_rebuild_index
from app.services.users import get_user_by_id, list_all_users, update_user
from app.services.workspaces import list_all_workspaces_with_member_counts

router = APIRouter(prefix="/admin")


def _to_admin_user_response(user: User, roles: list[str], rank: int | None) -> AdminUserResponse:
    return AdminUserResponse(
        id=user.id, email=user.email, roles=roles, platform_rank=rank, is_active=user.is_active,
        created_at=user.created_at,
    )


async def _admin_user_response(user: User) -> AdminUserResponse:
    roles = await get_platform_role_names(user.id)
    ranks = await get_platform_ranks_for_users([user.id])
    return _to_admin_user_response(user, roles, ranks.get(user.id))


async def _role_response(role: Role, permission_keys: list[str], actor_id: str) -> RoleResponse:
    addable = await get_addable_permissions_by_role(actor_id)
    return RoleResponse(
        id=role.id, name=role.name, scope=role.scope, rank=role.rank, is_system=role.is_system,
        permissions=permission_keys, addable_permissions=addable.get(role.id, []),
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
    # One query for every listed user's roles (and one for their ranks), not
    # one per user - see get_platform_role_names_for_users()'s docstring.
    user_ids = [u.id for u in users]
    roles_by_user = await get_platform_role_names_for_users(user_ids)
    ranks_by_user = await get_platform_ranks_for_users(user_ids)
    return success_response(
        data=[
            _to_admin_user_response(u, roles_by_user.get(u.id, []), ranks_by_user.get(u.id)) for u in users
        ],
        message="Users retrieved",
    )


@router.patch(
    "/users/{user_id}",
    response_model=APIResponse[AdminUserResponse],
    summary=(
        "Activate/deactivate a user (requires platform.users.manage and a more senior rank than theirs)"
    ),
)
async def patch_user(
    user_id: str,
    payload: UpdateUserRequest,
    admin: User = Depends(require_platform_permission(PLATFORM_USERS_MANAGE)),
) -> APIResponse[AdminUserResponse]:
    user = await update_user(admin.id, user_id, is_active=payload.is_active)
    return success_response(data=await _admin_user_response(user), message="User updated")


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
    return success_response(data=await _admin_user_response(user), message="User role updated")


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


_INDEX_AFFECTING_FIELDS = {
    "chunking_strategy",
    "chunk_size",
    "chunk_overlap",
    "semantic_similarity_threshold",
    "embedding_provider_id",
}


def _to_rag_settings_response(detail: PipelineDetail, warning: str | None = None) -> RagSettingsResponse:
    gen, ret, idx = detail.generation_config, detail.retrieval_config, detail.index_config
    return RagSettingsResponse(
        pipeline_id=detail.pipeline.id,
        pipeline_name=detail.pipeline.name,
        pipeline_version=detail.pipeline.version,
        llm_provider_id=detail.llm_provider.id,
        llm_provider=detail.llm_provider.provider,
        llm_model=detail.llm_provider.model_name,
        llm_temperature=gen.temperature,
        llm_top_p=gen.top_p,
        llm_max_tokens=gen.max_tokens,
        system_prompt_id=gen.system_prompt_id,
        system_prompt=detail.system_prompt.content if detail.system_prompt else None,
        response_format=gen.response_format,
        enable_streaming=gen.enable_streaming,
        enable_citations=gen.enable_citations,
        rag_top_k=ret.top_k,
        rag_candidate_pool_size=ret.candidate_pool_size,
        rag_similarity_threshold=ret.similarity_threshold,
        search_type=ret.search_type,
        hybrid_alpha=ret.hybrid_alpha,
        reranker_provider_id=detail.reranker_provider.id if detail.reranker_provider else None,
        reranker_provider=detail.reranker_provider.provider if detail.reranker_provider else None,
        reranker_model=detail.reranker_provider.model_name if detail.reranker_provider else None,
        enable_query_rewrite=ret.enable_query_rewrite,
        rewrite_prompt_id=ret.rewrite_prompt_id,
        rewrite_prompt=detail.rewrite_prompt.content if detail.rewrite_prompt else None,
        enable_context_compression=ret.enable_context_compression,
        compression_prompt_id=ret.compression_prompt_id,
        compression_prompt=detail.compression_prompt.content if detail.compression_prompt else None,
        enable_multi_query=ret.enable_multi_query,
        multi_query_count=ret.multi_query_count,
        chunking_strategy=idx.chunking_strategy,
        chunk_size=idx.chunk_size,
        chunk_overlap=idx.chunk_overlap,
        semantic_similarity_threshold=idx.semantic_similarity_threshold,
        embedding_provider_id=detail.embedding_provider.id,
        embedding_provider=detail.embedding_provider.provider,
        embedding_model=detail.embedding_provider.model_name,
        updated_at=detail.pipeline.created_at,
        updated_by=detail.pipeline.created_by,
        warning=warning,
    )


@router.get(
    "/rag-settings",
    response_model=APIResponse[RagSettingsResponse | None],
    summary=(
        "Get the currently active AI pipeline configuration, or null if none has been configured "
        "yet (requires platform.rag_settings.manage)"
    ),
)
async def get_rag_settings(
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[RagSettingsResponse | None]:
    detail = await find_active_pipeline_detail()
    if detail is None:
        return success_response(data=None, message="The AI pipeline is not configured yet")
    return success_response(data=_to_rag_settings_response(detail), message="RAG settings retrieved")


@router.patch(
    "/rag-settings",
    response_model=APIResponse[RagSettingsResponse],
    summary=(
        "Change the active AI pipeline configuration at runtime, no restart required. The first "
        "call must set both llm_provider_id and embedding_provider_id "
        "(requires platform.rag_settings.manage)"
    ),
)
async def patch_rag_settings(
    payload: UpdateRagSettingsRequest,
    admin: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[RagSettingsResponse]:
    # model_fields_set (not model_dump(exclude_none=True)) - a field the
    # client explicitly sent as null (e.g. clearing reranker_provider_id to
    # disable reranking) must reach update_runtime_settings() as None, not
    # be silently dropped as if it were never mentioned. See that
    # function's docstring.
    changed_fields = payload.model_dump(include=payload.model_fields_set)
    was_configured = await find_active_pipeline_detail() is not None
    await update_runtime_settings(admin.id, **changed_fields)
    detail = await get_active_pipeline_detail()

    # Creating the first pipeline can't have left any document out of date.
    index_fields_changed = _INDEX_AFFECTING_FIELDS & changed_fields.keys() if was_configured else set()
    warning = (
        "Indexing configuration changed ({}) - existing documents won't reflect the new chunking/"
        "embedding settings until you rebuild the index.".format(", ".join(sorted(index_fields_changed)))
        if index_fields_changed
        else None
    )
    return success_response(
        data=_to_rag_settings_response(detail, warning=warning), message="RAG settings updated"
    )


@router.get(
    "/model-providers",
    response_model=APIResponse[list[ModelProviderResponse]],
    summary=(
        "List available LLM/embedding/reranker providers, optionally filtered by kind "
        "(requires platform.rag_settings.manage)"
    ),
)
async def list_model_providers_endpoint(
    kind: str | None = None,
    active_only: bool = True,
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[list[ModelProviderResponse]]:
    providers = await list_model_providers(kind, active_only=active_only)
    return success_response(
        data=[ModelProviderResponse.model_validate(p) for p in providers],
        message="Model providers retrieved",
    )


@router.post(
    "/model-providers",
    response_model=APIResponse[ModelProviderResponse],
    summary="Add a new LLM/embedding/reranker provider (requires platform.rag_settings.manage)",
)
async def create_model_provider_endpoint(
    payload: CreateModelProviderRequest,
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[ModelProviderResponse]:
    provider = await create_model_provider(
        kind=payload.kind,
        provider=payload.provider,
        model_name=payload.model_name,
        display_name=payload.display_name,
        base_url=payload.base_url,
        secret_env_var=payload.secret_env_var,
        config=payload.config,
    )
    return success_response(
        data=ModelProviderResponse.model_validate(provider), message="Model provider created"
    )


@router.patch(
    "/model-providers/{provider_id}",
    response_model=APIResponse[ModelProviderResponse],
    summary=(
        "Update or deactivate/reactivate a provider (requires platform.rag_settings.manage). "
        "kind can't be changed - create a new provider instead."
    ),
)
async def update_model_provider_endpoint(
    provider_id: str,
    payload: UpdateModelProviderRequest,
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[ModelProviderResponse]:
    # Same model_fields_set reasoning as PATCH /rag-settings - an explicit
    # null (e.g. clearing base_url) must reach the service layer as None,
    # not be silently dropped as "unspecified".
    changed_fields = payload.model_dump(include=payload.model_fields_set)
    provider = await update_model_provider(provider_id, **changed_fields)
    return success_response(
        data=ModelProviderResponse.model_validate(provider), message="Model provider updated"
    )


@router.delete(
    "/model-providers/{provider_id}",
    response_model=APIResponse[None],
    summary=(
        "Permanently delete a provider that's never been used by any pipeline configuration "
        "(requires platform.rag_settings.manage). Referenced providers must be deactivated instead."
    ),
)
async def delete_model_provider_endpoint(
    provider_id: str,
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[None]:
    await delete_model_provider(provider_id)
    return success_response(data=None, message="Model provider deleted")


@router.get(
    "/prompt-templates",
    response_model=APIResponse[list[PromptTemplateResponse]],
    summary=(
        "List prompt templates (every version), optionally filtered by role "
        "(requires platform.rag_settings.manage)"
    ),
)
async def list_prompt_templates_endpoint(
    role: str | None = None,
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[list[PromptTemplateResponse]]:
    templates = await list_prompt_templates(role)
    return success_response(
        data=[PromptTemplateResponse.model_validate(t) for t in templates],
        message="Prompt templates retrieved",
    )


@router.post(
    "/prompt-templates",
    response_model=APIResponse[PromptTemplateResponse],
    summary=(
        "Create a new prompt template version (requires platform.rag_settings.manage). "
        "Doesn't activate it - PATCH /admin/rag-settings with its id to do that."
    ),
)
async def create_prompt_template_endpoint(
    payload: CreatePromptTemplateRequest,
    admin: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[PromptTemplateResponse]:
    template = await create_prompt_template(
        payload.role, payload.name, payload.content, admin.id
    )
    return success_response(
        data=PromptTemplateResponse.model_validate(template), message="Prompt template created"
    )


@router.post(
    "/rag-settings/rebuild-index",
    response_model=APIResponse[RebuildIndexStatusResponse],
    summary=(
        "Rebuild the search index under the active indexing settings, keeping the old one until "
        "it succeeds (requires platform.rag_settings.manage)"
    ),
)
async def start_rebuild_index_endpoint(
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[RebuildIndexStatusResponse]:
    status = await start_rebuild_index()
    return success_response(data=RebuildIndexStatusResponse(**status), message="Index rebuild started")


@router.get(
    "/rag-settings/rebuild-index",
    response_model=APIResponse[RebuildIndexStatusResponse],
    summary="Get the current/last index rebuild job's status (requires platform.rag_settings.manage)",
)
async def get_rebuild_index_status_endpoint(
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[RebuildIndexStatusResponse]:
    status = get_rebuild_status()
    return success_response(data=RebuildIndexStatusResponse(**status), message="Rebuild status retrieved")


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
    "/llm-calls",
    response_model=APIResponse[list[LLMCallResponse]],
    summary="List recent LLM/embedding call records (requires platform.rag_settings.manage)",
)
async def get_llm_calls(
    limit: int = 200,
    provider: str | None = None,
    model: str | None = None,
    call_type: str | None = None,
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[list[LLMCallResponse]]:
    calls = await list_llm_calls(limit=limit, provider=provider, model=model, call_type=call_type)
    return success_response(
        data=[LLMCallResponse.model_validate(c) for c in calls],
        message="LLM calls retrieved",
    )


@router.get(
    "/monitoring",
    response_model=APIResponse[MonitoringSummary],
    summary="Question times, token use, indexing and errors (requires platform.rag_settings.manage)",
)
async def get_monitoring(
    time_range: Literal["24h", "7d", "30d"] = Query("24h", alias="range"),
    utc_offset_minutes: int = Query(0, ge=-14 * 60, le=14 * 60),
    _: User = Depends(require_platform_permission(PLATFORM_RAG_SETTINGS_MANAGE)),
) -> APIResponse[MonitoringSummary]:
    summary = await summarise(time_range, utc_offset_minutes)
    return success_response(data=MonitoringSummary(**summary), message="Monitoring summary retrieved")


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
    user: User = Depends(get_current_user),
) -> APIResponse[list[RoleResponse]]:
    roles = await list_all_roles()
    addable = await get_addable_permissions_by_role(user.id)
    return success_response(
        data=[
            RoleResponse(
                id=role.id, name=role.name, scope=role.scope, rank=role.rank,
                is_system=role.is_system, permissions=permission_keys,
                addable_permissions=addable.get(role.id, []),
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
        data=await _role_response(role, payload.permissions, admin.id),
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
        data=await _role_response(role, permission_keys, admin.id),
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
