from __future__ import annotations

from pathlib import Path

from alembic.config import Config

from alembic import command

_ALEMBIC_INI = Path(__file__).resolve().parents[3] / "alembic.ini"


def run_migrations() -> None:
    config = Config(str(_ALEMBIC_INI))
    command.upgrade(config, "head")
