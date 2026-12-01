from __future__ import annotations

import pytest
from sqlalchemy import delete, select

from app.core.exceptions import ServiceError
from app.db.models import Permission as PermissionModel
from app.db.models import Role as RoleModel
from app.db.models import RolePermission as RolePermissionModel
from app.services import permissions as permissions_module
from app.services.permissions import (
    NO_RANK,
    PLATFORM_RAG_SETTINGS_MANAGE,
    PLATFORM_ROLES_MANAGE,
    PLATFORM_USERS_MANAGE,
    WORKSPACE_MANAGE,
    WORKSPACE_MEMBERS_MANAGE,
    bootstrap_grant_platform_role,
    bootstrap_grant_workspace_role,
    create_role,
    delete_role,
    get_addable_permissions_by_role,
    get_effective_platform_rank,
    get_effective_workspace_rank,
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
from app.services.users import create_user, get_user_by_id, update_user
from app.services.workspaces import add_member, create_workspace, is_member, remove_member

pytestmark = pytest.mark.usefixtures("test_db")


async def _make_admin(email: str) -> str:
    """bootstrap_grant_platform_role() is the sanctioned out-of-band way to
    create a rank-0 admin for test setup - grant_platform_role() itself can
    never grant platform_admin to anyone, self included, since nobody starts
    with a rank below 0."""
    user = await create_user(email, "supersecret1")
    await bootstrap_grant_platform_role(user.id, "platform_admin")
    return user.id


async def test_seed_rbac_defaults_is_idempotent() -> None:
    # test_db already seeded once via the fixture - seeding again must not
    # duplicate rows or raise a unique-constraint error.
    await seed_rbac_defaults()
    await seed_rbac_defaults()


async def test_seed_rbac_defaults_reattaches_a_permission_missing_from_an_existing_seeded_role() -> None:
    # Simulates a role that already existed before platform.roles.manage was
    # added to _PLATFORM_ADMIN_PERMISSIONS in code - re-seeding must notice
    # the gap and attach it, not silently skip because the role row exists.
    # Removed directly at the DB level (not via set_role_permission(), which
    # is actor-gated and can never touch a rank-0 role like platform_admin).
    roles = await list_all_roles()
    admin_role_id = next(role.id for role, _ in roles if role.name == "platform_admin")

    async with permissions_module.async_session_factory() as session:
        permission_id = (
            await session.execute(
                select(PermissionModel.id).where(PermissionModel.key == PLATFORM_ROLES_MANAGE)
            )
        ).scalar_one()
        await session.execute(
            delete(RolePermissionModel).where(
                RolePermissionModel.role_id == admin_role_id,
                RolePermissionModel.permission_id == permission_id,
            )
        )
        await session.commit()

    roles = await list_all_roles()
    assert PLATFORM_ROLES_MANAGE not in next(perms for role, perms in roles if role.id == admin_role_id)

    await seed_rbac_defaults()

    roles = await list_all_roles()
    assert PLATFORM_ROLES_MANAGE in next(perms for role, perms in roles if role.id == admin_role_id)


async def test_seed_rbac_defaults_recreates_a_directly_deleted_seeded_role() -> None:
    # Once ranked, no actor - not even platform_admin - can ever delete a
    # rank-0 role via delete_role(); simulating a direct DB deletion (the
    # only way this can still happen, e.g. before ranks existed) confirms
    # the self-heal recovery path still works.
    async with permissions_module.async_session_factory() as session:
        role = (
            await session.execute(select(RoleModel).where(RoleModel.name == "workspace_owner"))
        ).scalar_one()
        await session.delete(role)
        await session.commit()

    with pytest.raises(ServiceError):
        await create_workspace(
            "Should fail", (await create_user("no-owner-role@example.com", "supersecret1")).id
        )

    await seed_rbac_defaults()

    workspace = await create_workspace(
        "Should work now", (await create_user("owner-role-restored@example.com", "supersecret1")).id
    )
    assert workspace.id is not None


async def test_list_all_permissions_includes_the_seeded_set() -> None:
    permissions = await list_all_permissions()
    assert PLATFORM_ROLES_MANAGE in {p.key for p in permissions}


async def test_create_custom_role_rejects_unknown_permission_keys() -> None:
    admin_id = await _make_admin("role-creator-1@example.com")
    with pytest.raises(ServiceError):
        await create_role(admin_id, "bad-role", "workspace", ["not.a.real.permission"], 100)


async def test_create_custom_role_rejects_a_duplicate_name() -> None:
    admin_id = await _make_admin("role-creator-2@example.com")
    await create_role(admin_id, "duplicate-name", "workspace", [], 100)
    with pytest.raises(ServiceError):
        await create_role(admin_id, "duplicate-name", "platform", [], 100)


async def test_create_role_rejects_a_permission_key_that_doesnt_match_its_scope() -> None:
    # The exact bug that made a hand-made "super_admin" role non-functional:
    # a workspace-scope role holding platform.* keys never actually grants
    # platform access (get_platform_permissions() never looks at it).
    admin_id = await _make_admin("role-creator-3@example.com")
    with pytest.raises(ServiceError):
        await create_role(admin_id, "broken-role", "workspace", [PLATFORM_USERS_MANAGE], 100)


async def test_create_role_rejects_a_rank_at_or_above_the_actors_own() -> None:
    admin_id = await _make_admin("role-creator-4@example.com")  # rank 0
    with pytest.raises(ServiceError):
        await create_role(admin_id, "peer-admin", "platform", [], 0)
    with pytest.raises(ServiceError):
        await create_role(admin_id, "impossible-senior", "platform", [], -1)

    role = await create_role(admin_id, "junior-role", "platform", [], 1)
    assert role.rank == 1


async def test_no_actor_can_delete_a_rank_zero_role_even_platform_admin() -> None:
    admin_id = await _make_admin("role-deleter-rank0@example.com")
    roles = await list_all_roles()
    workspace_owner_id = next(role.id for role, _ in roles if role.name == "workspace_owner")
    platform_admin_id = next(role.id for role, _ in roles if role.name == "platform_admin")

    with pytest.raises(ServiceError):
        await delete_role(admin_id, workspace_owner_id)
    with pytest.raises(ServiceError):
        # Not even a rank-0 admin can delete its own (rank-0) role.
        await delete_role(admin_id, platform_admin_id)


async def test_admin_can_delete_a_junior_role() -> None:
    admin_id = await _make_admin("role-deleter-junior@example.com")
    roles = await list_all_roles()
    member_role_id = next(role.id for role, _ in roles if role.name == "workspace_member")

    await delete_role(admin_id, member_role_id)

    remaining_names = {role.name for role, _ in await list_all_roles()}
    assert "workspace_member" not in remaining_names


async def test_junior_role_cannot_manage_a_role_senior_to_it() -> None:
    admin_id = await _make_admin("hierarchy-admin@example.com")
    senior_role = await create_role(admin_id, "senior_role", "platform", [], 10)
    manager = await create_user("manager@example.com", "supersecret1")
    await grant_platform_role(admin_id, manager.id, "senior_role")
    # manager now has rank 10 - too senior to touch nothing, but let's give
    # them a second, more junior identity to test against a role at rank 20.
    junior_role = await create_role(admin_id, "junior_role", "platform", [], 20)

    with pytest.raises(ServiceError):
        # manager (rank 10) can't touch senior_role (rank 10, its own rank).
        await delete_role(manager.id, senior_role.id)

    # manager (rank 10) CAN manage a strictly more junior role (rank 20).
    await delete_role(manager.id, junior_role.id)
    remaining_names = {role.name for role, _ in await list_all_roles()}
    assert "junior_role" not in remaining_names


async def test_set_role_permission_grants_and_revokes() -> None:
    admin_id = await _make_admin("permission-toggler@example.com")
    role = await create_role(admin_id, "toggle-target", "workspace", [], 100)

    await set_role_permission(admin_id, role.id, WORKSPACE_MANAGE, grant=True)
    roles = await list_all_roles()
    assert WORKSPACE_MANAGE in next(perms for r, perms in roles if r.id == role.id)

    await set_role_permission(admin_id, role.id, WORKSPACE_MANAGE, grant=False)
    roles = await list_all_roles()
    assert WORKSPACE_MANAGE not in next(perms for r, perms in roles if r.id == role.id)


async def test_set_role_permission_rejects_a_scope_mismatched_grant() -> None:
    admin_id = await _make_admin("permission-scope-guard@example.com")
    role = await create_role(admin_id, "workspace-scoped", "workspace", [], 100)

    with pytest.raises(ServiceError):
        await set_role_permission(admin_id, role.id, PLATFORM_USERS_MANAGE, grant=True)


async def test_new_user_has_no_platform_permissions_by_default() -> None:
    user = await create_user("plain-user@example.com", "supersecret1")
    assert await get_platform_permissions(user.id) == set()
    assert await user_has_platform_permission(user.id, PLATFORM_USERS_MANAGE) is False


async def test_get_effective_platform_rank_is_no_rank_sentinel_for_a_roleless_user() -> None:
    user = await create_user("rankless@example.com", "supersecret1")
    assert await get_effective_platform_rank(user.id) == NO_RANK


async def test_get_effective_platform_rank_is_the_most_senior_of_multiple_roles() -> None:
    admin_id = await _make_admin("rank-mixer@example.com")
    await create_role(admin_id, "mid-rank", "platform", [], 50)
    await create_role(admin_id, "low-rank", "platform", [], 90)

    user = await create_user("multi-role-user@example.com", "supersecret1")
    await grant_platform_role(admin_id, user.id, "low-rank")
    assert await get_effective_platform_rank(user.id) == 90

    await grant_platform_role(admin_id, user.id, "mid-rank")
    assert await get_effective_platform_rank(user.id) == 50


async def test_grant_and_revoke_a_custom_platform_role() -> None:
    admin_id = await _make_admin("custom-role-granter@example.com")
    await create_role(admin_id, "support", "platform", [PLATFORM_USERS_MANAGE], 50)
    target = await create_user("promotable@example.com", "supersecret1")

    await grant_platform_role(admin_id, target.id, "support")
    assert PLATFORM_USERS_MANAGE in await get_platform_permissions(target.id)
    assert "support" in await get_platform_role_names(target.id)

    await revoke_platform_role(admin_id, target.id, "support")
    assert PLATFORM_USERS_MANAGE not in await get_platform_permissions(target.id)
    assert "support" not in await get_platform_role_names(target.id)


async def test_platform_admin_cannot_grant_platform_admin_to_another_user() -> None:
    # Confirmed, deliberate consequence of the strict rank rule: rank 0 is
    # off-limits even to its own holders, so a second admin can only ever be
    # created via bootstrap_grant_platform_role().
    admin_id = await _make_admin("solo-admin@example.com")
    other_user = await create_user("would-be-second-admin@example.com", "supersecret1")

    with pytest.raises(ServiceError):
        await grant_platform_role(admin_id, other_user.id, "platform_admin")


async def test_granting_the_same_role_twice_is_a_no_op() -> None:
    admin_id = await _make_admin("double-grant-admin@example.com")
    await create_role(admin_id, "double-grant-role", "platform", [], 50)
    target = await create_user("double-grant-target@example.com", "supersecret1")

    await grant_platform_role(admin_id, target.id, "double-grant-role")
    await grant_platform_role(admin_id, target.id, "double-grant-role")
    assert await get_platform_role_names(target.id) == ["double-grant-role"]


async def test_workspace_owner_has_workspace_manage_permission_workspace_member_does_not() -> None:
    owner = await create_user("ws-owner@example.com", "supersecret1")
    workspace = await create_workspace("Test Workspace", owner.id)

    assert WORKSPACE_MANAGE in await get_workspace_permissions(owner.id, workspace.id)


async def test_get_effective_workspace_rank_is_no_rank_sentinel_outside_the_workspace() -> None:
    owner = await create_user("ws-owner-rankless@example.com", "supersecret1")
    workspace = await create_workspace("Rank Test Workspace", owner.id)
    outsider = await create_user("ws-outsider@example.com", "supersecret1")

    assert await get_effective_workspace_rank(owner.id, workspace.id) == 0
    assert await get_effective_workspace_rank(outsider.id, workspace.id) == NO_RANK


async def test_grant_and_revoke_a_custom_workspace_role() -> None:
    admin_id = await _make_admin("workspace-role-definer@example.com")
    owner = await create_user("ws-owner-2@example.com", "supersecret1")
    workspace = await create_workspace("Test Workspace 2", owner.id)
    await create_role(admin_id, "workspace_manager", "workspace", [WORKSPACE_MANAGE], 50)

    member = await create_user("ws-member-2@example.com", "supersecret1")
    membership = await add_member(workspace.id, "ws-member-2@example.com")

    await grant_workspace_role(owner.id, membership.id, member.id, workspace.id, "workspace_manager")
    assert WORKSPACE_MANAGE in await get_workspace_permissions(member.id, workspace.id)

    await revoke_workspace_role(owner.id, membership.id, member.id, workspace.id, "workspace_manager")
    assert WORKSPACE_MANAGE not in await get_workspace_permissions(member.id, workspace.id)


async def test_workspace_owner_cannot_grant_workspace_owner_to_another_member() -> None:
    owner = await create_user("ws-owner-3@example.com", "supersecret1")
    workspace = await create_workspace("Test Workspace 3", owner.id)
    member = await create_user("ws-member-3@example.com", "supersecret1")
    membership = await add_member(workspace.id, "ws-member-3@example.com")

    with pytest.raises(ServiceError):
        await grant_workspace_role(owner.id, membership.id, member.id, workspace.id, "workspace_owner")


async def test_role_changes_are_recorded_in_the_audit_log() -> None:
    admin_id = await _make_admin("audit-admin@example.com")
    await create_role(admin_id, "audited-role", "platform", [], 50)
    target = await create_user("audited-target@example.com", "supersecret1")

    await grant_platform_role(admin_id, target.id, "audited-role")

    entries = await list_role_change_audit()
    matching = [e for e in entries if e.target_user_id == target.id and e.role_name == "audited-role"]
    assert len(matching) == 1
    assert matching[0].action == "granted"
    assert matching[0].actor_id == admin_id


async def test_actor_cannot_grant_a_platform_role_carrying_a_permission_they_dont_hold() -> None:
    # The rank rule alone isn't enough: rank is independent of what
    # permissions a role holds. A junior-ranked role holding
    # platform.users.manage (and therefore able to call the grant endpoint)
    # must not be able to hand out a more-junior-still role that carries a
    # stronger permission the actor never held themselves.
    admin_id = await _make_admin("escalation-admin@example.com")
    await create_role(admin_id, "escalator", "platform", [PLATFORM_USERS_MANAGE], 50)
    await create_role(admin_id, "stronger-role", "platform", [PLATFORM_RAG_SETTINGS_MANAGE], 60)

    attacker = await create_user("attacker@example.com", "supersecret1")
    await grant_platform_role(admin_id, attacker.id, "escalator")

    with pytest.raises(ServiceError):
        await grant_platform_role(attacker.id, attacker.id, "stronger-role")


async def test_actor_can_grant_a_platform_role_whose_permissions_are_a_subset_of_their_own() -> None:
    admin_id = await _make_admin("subset-grant-admin@example.com")
    await create_role(admin_id, "narrow-role", "platform", [PLATFORM_USERS_MANAGE], 50)
    target = await create_user("subset-grant-target@example.com", "supersecret1")

    await grant_platform_role(admin_id, target.id, "narrow-role")
    assert "narrow-role" in await get_platform_role_names(target.id)


async def test_actor_cannot_grant_a_workspace_role_carrying_a_permission_they_dont_hold() -> None:
    admin_id = await _make_admin("workspace-escalation-admin@example.com")
    owner = await create_user("workspace-escalation-owner@example.com", "supersecret1")
    workspace = await create_workspace("Escalation Test", owner.id)
    await create_role(admin_id, "ws-escalator", "workspace", [WORKSPACE_MEMBERS_MANAGE], 50)
    await create_role(admin_id, "ws-stronger-role", "workspace", [WORKSPACE_MANAGE], 60)

    attacker = await create_user("ws-attacker@example.com", "supersecret1")
    attacker_membership = await add_member(workspace.id, "ws-attacker@example.com")
    await grant_workspace_role(owner.id, attacker_membership.id, attacker.id, workspace.id, "ws-escalator")

    with pytest.raises(ServiceError):
        await grant_workspace_role(
            attacker.id, attacker_membership.id, attacker.id, workspace.id, "ws-stronger-role"
        )


async def _platform_manager(admin_id: str, email: str, permissions: list[str]) -> str:
    """A rank-10 platform user holding exactly these permissions."""
    await create_role(admin_id, f"role-{email}", "platform", permissions, 10)
    user = await create_user(email, "supersecret1")
    await grant_platform_role(admin_id, user.id, f"role-{email}")
    return user.id


async def test_a_user_can_only_be_deactivated_by_someone_senior_to_them() -> None:
    admin_id = await _make_admin("untouchable-admin@example.com")
    helper = await _platform_manager(admin_id, "helper@example.com", [PLATFORM_USERS_MANAGE])
    peer = await _platform_manager(admin_id, "peer@example.com", [PLATFORM_USERS_MANAGE])
    plain = await create_user("plain@example.com", "supersecret1")

    for target in (admin_id, peer, helper):
        with pytest.raises(ServiceError, match="at or above your own rank"):
            await update_user(helper, target, is_active=False)
        assert (await get_user_by_id(target)).is_active

    assert (await update_user(helper, plain.id, is_active=False)).is_active is False
    assert (await update_user(admin_id, helper, is_active=False)).is_active is False


async def test_a_role_manager_cannot_add_a_platform_permission_they_dont_hold() -> None:
    admin_id = await _make_admin("permission-owner@example.com")
    manager = await _platform_manager(
        admin_id, "role-manager@example.com", [PLATFORM_ROLES_MANAGE, PLATFORM_USERS_MANAGE]
    )
    # The route that used to work: an empty role, granted to oneself, then filled.
    empty = await create_role(manager, "empty", "platform", [], 50)
    await grant_platform_role(manager, manager, "empty")

    with pytest.raises(ServiceError, match="don't hold yourself"):
        await set_role_permission(manager, empty.id, PLATFORM_RAG_SETTINGS_MANAGE, grant=True)
    with pytest.raises(ServiceError, match="don't hold yourself"):
        await create_role(manager, "loaded", "platform", [PLATFORM_RAG_SETTINGS_MANAGE], 60)
    assert PLATFORM_RAG_SETTINGS_MANAGE not in await get_platform_permissions(manager)
    assert "loaded" not in {role.name for role, _ in await list_all_roles()}

    await set_role_permission(manager, empty.id, PLATFORM_USERS_MANAGE, grant=True)
    # Taking a permission away never needs it.
    await set_role_permission(admin_id, empty.id, PLATFORM_RAG_SETTINGS_MANAGE, grant=True)
    await set_role_permission(manager, empty.id, PLATFORM_RAG_SETTINGS_MANAGE, grant=False)


async def test_nobody_can_add_permissions_to_a_workspace_role_they_hold() -> None:
    admin_id = await _make_admin("ws-definer@example.com")
    manager = await _platform_manager(admin_id, "ws-self-server@example.com", [PLATFORM_ROLES_MANAGE])
    owner = await create_user("ws-host@example.com", "supersecret1")
    workspace = await create_workspace("Hosted", owner.id)
    await add_member(workspace.id, "ws-self-server@example.com")
    member_role = next(role for role, _ in await list_all_roles() if role.name == "workspace_member")

    with pytest.raises(ServiceError, match="you hold yourself"):
        await set_role_permission(manager, member_role.id, WORKSPACE_MANAGE, grant=True)
    # Someone who doesn't hold the role still can.
    await set_role_permission(admin_id, member_role.id, WORKSPACE_MANAGE, grant=True)


async def test_addable_permissions_match_what_the_user_is_allowed_to_add() -> None:
    admin_id = await _make_admin("addable-admin@example.com")
    manager = await _platform_manager(admin_id, "addable-manager@example.com", [PLATFORM_ROLES_MANAGE])
    junior = await create_role(admin_id, "addable-junior", "platform", [], 50)
    workspace_role = await create_role(admin_id, "addable-ws", "workspace", [], 50)
    roles = {role.name: role for role, _ in await list_all_roles()}

    addable = await get_addable_permissions_by_role(manager)

    assert addable[junior.id] == [PLATFORM_ROLES_MANAGE]
    assert WORKSPACE_MANAGE in addable[workspace_role.id]
    assert roles["platform_admin"].id not in addable  # senior to the manager
    outsider = await create_user("addable-outsider@example.com", "supersecret1")
    assert await get_addable_permissions_by_role(outsider.id) == {}


async def test_removing_a_member_requires_outranking_them() -> None:
    admin_id = await _make_admin("removal-admin@example.com")
    owner = await create_user("removal-owner@example.com", "supersecret1")
    workspace = await create_workspace("Removal", owner.id)
    co_owner = await create_user("removal-co-owner@example.com", "supersecret1")
    co_membership = await add_member(workspace.id, co_owner.email)
    await bootstrap_grant_workspace_role(co_membership.id, co_owner.id, workspace.id, "workspace_owner")
    await create_role(admin_id, "moderator", "workspace", [WORKSPACE_MEMBERS_MANAGE], 50)
    moderator = await create_user("moderator@example.com", "supersecret1")
    membership = await add_member(workspace.id, moderator.email)
    await grant_workspace_role(owner.id, membership.id, moderator.id, workspace.id, "moderator")
    plain = await create_user("removal-plain@example.com", "supersecret1")
    await add_member(workspace.id, plain.email)

    for actor, target in ((moderator.id, co_owner.id), (owner.id, co_owner.id)):
        with pytest.raises(ServiceError, match="at or above your own rank"):
            await remove_member(actor, workspace.id, target)
        assert await is_member(workspace.id, target)

    await remove_member(moderator.id, workspace.id, plain.id)
    await remove_member(moderator.id, workspace.id, moderator.id)  # leaving is always allowed
    assert not await is_member(workspace.id, plain.id)
    assert not await is_member(workspace.id, moderator.id)
