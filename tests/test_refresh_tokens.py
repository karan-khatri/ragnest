from __future__ import annotations

import pytest

from app.core.security import decode_refresh_token
from app.services.refresh_tokens import (
    issue_refresh_token,
    revoke_all_refresh_tokens_for_user,
    revoke_refresh_token,
    rotate_refresh_token,
)

pytestmark = pytest.mark.usefixtures("test_db")


async def test_issue_refresh_token_returns_a_token_that_decodes_to_the_same_user() -> None:
    token = await issue_refresh_token("user-1")

    user_id, jti = decode_refresh_token(token)
    assert user_id == "user-1"
    assert jti


async def test_rotate_refresh_token_returns_a_new_valid_token() -> None:
    token = await issue_refresh_token("user-1")
    _, jti = decode_refresh_token(token)

    new_token = await rotate_refresh_token("user-1", jti)

    assert new_token is not None
    new_user_id, new_jti = decode_refresh_token(new_token)
    assert new_user_id == "user-1"
    assert new_jti != jti


async def test_rotate_refresh_token_rejects_replay_of_an_already_rotated_token() -> None:
    token = await issue_refresh_token("user-1")
    _, jti = decode_refresh_token(token)

    first_rotation = await rotate_refresh_token("user-1", jti)
    assert first_rotation is not None

    second_rotation = await rotate_refresh_token("user-1", jti)
    assert second_rotation is None


async def test_rotate_refresh_token_rejects_a_jti_for_a_different_user() -> None:
    token = await issue_refresh_token("user-1")
    _, jti = decode_refresh_token(token)

    result = await rotate_refresh_token("user-2", jti)

    assert result is None


async def test_revoke_refresh_token_prevents_further_rotation() -> None:
    token = await issue_refresh_token("user-1")
    _, jti = decode_refresh_token(token)

    await revoke_refresh_token(jti)

    assert await rotate_refresh_token("user-1", jti) is None


async def test_revoke_all_refresh_tokens_for_user_only_affects_that_user() -> None:
    token_a1 = await issue_refresh_token("user-a")
    token_a2 = await issue_refresh_token("user-a")
    token_b = await issue_refresh_token("user-b")
    _, jti_a1 = decode_refresh_token(token_a1)
    _, jti_a2 = decode_refresh_token(token_a2)
    _, jti_b = decode_refresh_token(token_b)

    await revoke_all_refresh_tokens_for_user("user-a")

    assert await rotate_refresh_token("user-a", jti_a1) is None
    assert await rotate_refresh_token("user-a", jti_a2) is None
    assert await rotate_refresh_token("user-b", jti_b) is not None
