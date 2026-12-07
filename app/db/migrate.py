"""Programmatic and CLI Alembic migration runner."""

from __future__ import annotations

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import ROOT, load_settings
from app.db.engine import create_db_engine


def _alembic_config(database_url: str) -> Config:
    ini_path = ROOT / "alembic.ini"
    cfg = Config(str(ini_path))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


async def upgrade(engine: AsyncEngine, revision: str = "head") -> None:
    """Run Alembic upgrade using the given AsyncEngine (safe inside pytest event loops)."""
    cfg = _alembic_config(str(engine.url))

    def _run_upgrade(sync_conn) -> None:
        cfg.attributes["connection"] = sync_conn
        command.upgrade(cfg, revision)

    async with engine.begin() as conn:
        await conn.run_sync(_run_upgrade)


async def _cli_upgrade() -> None:
    load_dotenv(ROOT / ".env")
    settings = load_settings()
    engine = create_db_engine(settings)
    try:
        await upgrade(engine)
    finally:
        await engine.dispose()


def main() -> None:
    asyncio.run(_cli_upgrade())
    print("Database migration completed (head).")


if __name__ == "__main__":
    main()
