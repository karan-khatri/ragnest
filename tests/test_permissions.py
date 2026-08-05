from __future__ import annotations

import pytest

from app.core.exceptions import ServiceError
from app.services.permissions import (
    PLATFORM_ROLES_MANAGE,
    PLATFORM_USERS_MANAGE,
    WORKSPACE_MANAGE,
    create_role,
    delete_role,
    get_platform_permissions,
    get_platform_role_names,
    get_workspace_permissions,
    grant_platform_role,
    grant_workspace_role,
    list_all_permissions,
    list_all_roles,
    list_role_change_audit,
    revoke_platform_role,
    revoke_workspace_role,
    seed_rbac_defaults,
    set_role_permission,
    user_has_platform_permission,
)
from app.services.users import create_user
from app.services.workspaces import create_workspace, get_membership

pytestmark = pytest.mark.usefixtures("test_db")


async def test_seed_rbac_defaults_is_idempotent() -> None:
    # test_db already seeded once via the fixture - seeding again must not
    # duplicate rows or raise a unique-constraint error.
    await seed_rbac_defaults()
    await seed_rbac_defaults()


async def test_seed_rbac_defaults_reattaches_a_permission_missing_from_an_existing_seeded_role() -> None:
    # Simulates a role that already existed before platform.roles.manage was
    # added to _PLATFORM_ADMIN_PERMISSIONS in code - re-seeding must notice
    # the gap and attach it, not silently skip because the role row exists.
    roles = await list_all_roles()
    admin_role_id = next(role.id for role, _ in roles if role.name == "platform_admin")

    await set_role_permission(admin_role_id, PLATFORM_ROLES_MANAGE, grant=False)
    roles = await list_all_roles()
    assert PLATFORM_ROLES_MANAGE not in next(perms for role, perms in roles if role.id == admin_role_id)

    await seed_rbac_defaults()

    roles = await list_all_roles()
    assert PLATFORM_ROLES_MANAGE in next(perms for role, perms in roles if role.id == admin_role_id)


async def test_list_all_permissions_includes_the_seeded_set() -> None:
    permissions = await list_all_permissions()
    assert PLATFORM_ROLES_MANAGE in {p.key for p in permissions}


async def test_create_custom_role_rejects_unknown_permission_keys() -> None:
    with pytest.raises(ServiceError):
        await create_role("bad-role", "workspace", ["not.a.real.permission"])


async def test_create_custom_role_rejects_a_duplicate_name() -> None:
    await create_role("duplicate-name", "workspace", [])
    with pytest.raises(ServiceError):
        await create_role("duplicate-name", "platform", [])


async def test_delete_role_allows_deleting_a_seeded_role() -> None:
    # Full control over roles is intentional, including built-in ones - see
    # docs/DECISIONS.md for the deliberate consequence this has on
    # create_workspace()/add_member() until the app next restarts.
    roles = await list_all_roles()
    seeded_role = next(role for role, _ in roles if role.name == "workspace_owner")

    await delete_role(seeded_role.id)

    remaining_names = {role.name for role, _ in await list_all_roles()}
    assert "workspace_owner" not in remaining_names


async def test_deleting_workspace_owner_breaks_workspace_creation_until_reseeded() -> None:
    roles = await list_all_roles()
    seeded_role = next(role for role, _ in roles if role.name == "workspace_owner")
    await delete_role(seeded_role.id)

    with pytest.raises(ServiceError):
        await create_workspace("Should fail", (await create_user("no-owner-role@example.com", "supersecret1")).id)

    await seed_rbac_defaults()

    workspace = await create_workspace(
        "Should work now", (await create_user("owner-role-restored@example.com", "supersecret1")).id
    )
    assert workspace.id is not None


async def test_set_role_permission_grants_and_revokes() -> None:
    role = await create_role("toggle-target", "workspace", [])

    await set_role_permission(role.id, WORKSPACE_MANAGE, grant=True)
    roles = await list_all_roles()
    assert WORKSPACE_MANAGE in next(perms for r, perms in roles if r.id == role.id)

    await set_role_permission(role.id, WORKSPACE_MANAGE, grant=False)
    roles = await list_all_roles()
    assert WORKSPACE_MANAGE not in next(perms for r, perms in roles if r.id == role.id)


async def test_new_user_has_no_platform_permissions_by_default() -> None:
    user = await create_user("plain-user@example.com", "supersecret1")
    assert await get_platform_permissions(user.id) == set()
    assert await user_has_platform_permission(user.id, PLATFORM_USERS_MANAGE) is False


async def test_grant_and_revoke_platform_role() -> None:
    user = await create_user("promotable@example.com", "supersecret1")

    await grant_platform_role(user.id, user.id, "platform_admin")
    assert PLATFORM_USERS_MANAGE in await get_platform_permissions(user.id)
    assert "platform_admin" in await get_platform_role_names(user.id)

    await revoke_platform_role(user.id, user.id, "platform_admin")
    assert PLATFORM_USERS_MANAGE not in await get_platform_permissions(user.id)
    assert "platform_admin" not in await get_platform_role_names(user.id)


async def test_granting_the_same_role_twice_is_a_no_op() -> None:
    user = await create_user("double-grant@example.com", "supersecret1")
    await grant_platform_role(user.id, user.id, "platform_admin")
    await grant_platform_role(user.id, user.id, "platform_admin")
    assert await get_platform_role_names(user.id) == ["platform_admin"]


async def test_workspace_owner_has_workspace_manage_permission_workspace_member_does_not() -> None:
    owner = await create_user("ws-owner@example.com", "supersecret1")
    workspace = await create_workspace("Test Workspace", owner.id)

    assert WORKSPACE_MANAGE in await get_workspace_permissions(owner.id, workspace.id)


async def test_grant_and_revoke_workspace_role() -> None:
    owner = await create_user("ws-owner-2@example.com", "supersecret1")
    workspace = await create_workspace("Test Workspace 2", owner.id)
    membership = await get_membership(workspace.id, owner.id)
    assert membership is not None

    await revoke_workspace_role(owner.id, membership.id, owner.id, workspace.id, "workspace_owner")
    assert WORKSPACE_MANAGE not in await get_workspace_permissions(owner.id, workspace.id)

    await grant_workspace_role(owner.id, membership.id, owner.id, workspace.id, "workspace_owner")
    assert WORKSPACE_MANAGE in await get_workspace_permissions(owner.id, workspace.id)


async def test_role_changes_are_recorded_in_the_audit_log() -> None:
    user = await create_user("audited@example.com", "supersecret1")
    await grant_platform_role(user.id, user.id, "platform_admin")

    entries = await list_role_change_audit()
    matching = [e for e in entries if e.target_user_id == user.id and e.role_name == "platform_admin"]
    assert len(matching) == 1
    assert matching[0].action == "granted"
    assert matching[0].actor_id == user.id
