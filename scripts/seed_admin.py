#!/usr/bin/env python
"""Creates (or reuses) a user and grants them the platform_admin role.

Granting a rank-0 platform role can't be done through the API at all -
services/permissions.py's bootstrap_grant_platform_role() is deliberately
unreachable via any HTTP endpoint, since under the strict rank rule nobody,
not even an existing platform_admin, can ever grant a role at their own
rank to someone else. This script calls that function directly, which is
the sanctioned way to create the first platform_admin (or add another one).

platform_admin holds every platform-scoped permission (user management,
viewing every workspace, RAG settings, role management). It does not make
someone an owner of every workspace platform-wide - workspace management is
deliberately scoped per-membership, not globally overridable. This script
also ensures the target user has at least one workspace of their own
(their personal workspace, created the same way registration creates one),
where they're workspace_owner - together, platform_admin plus owning your
own workspace covers every permission this system has.

Idempotent - safe to re-run against an existing email; reuses the account
and no-ops if the role is already granted.

Usage:
    python scripts/seed_admin.py <email> <password>

Run it wherever the app's dependencies are installed and DATABASE_URL
points at the target database:
  - Native local dev (see README's "Local development" section):
      python scripts/seed_admin.py you@example.com 'a-real-password'
  - Against the dockerized stack, from the host:
      docker compose exec backend python scripts/seed_admin.py you@example.com 'a-real-password'
"""

from __future__ import annotations

import argparse
import asyncio

from app.services.permissions import bootstrap_grant_platform_role
from app.services.users import create_user, get_user_by_email
from app.services.workspaces import create_personal_workspace, list_workspaces_for_user


async def seed_admin(email: str, password: str) -> None:
    user = await get_user_by_email(email)
    if user is None:
        user = await create_user(email, password)
        print(f"Created user {email}")
    else:
        print(f"User {email} already exists - reusing it")

    if not await list_workspaces_for_user(user.id):
        workspace = await create_personal_workspace(user.id)
        print(f"Created personal workspace {workspace.name!r} ({user.email} is its owner)")

    await bootstrap_grant_platform_role(user.id, "platform_admin")
    print(f"{email} now holds platform_admin")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email")
    parser.add_argument("password")
    args = parser.parse_args()
    asyncio.run(seed_admin(args.email, args.password))


if __name__ == "__main__":
    main()
