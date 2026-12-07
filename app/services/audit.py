"""Audit logging helpers."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


async def write_audit_in_tx(
    conn: AsyncConnection,
    *,
    actor: str,
    action: str,
    target: str,
    detail: dict[str, Any] | None = None,
    now: int,
) -> None:
    await conn.execute(
        text(
            """
            INSERT INTO audit_logs (actor, action, target, detail_json, created_at)
            VALUES (:actor, :action, :target, :detail, :now)
            """
        ),
        {
            "actor": actor,
            "action": action,
            "target": target,
            "detail": json.dumps(detail or {}, ensure_ascii=False),
            "now": now,
        },
    )


async def write_audit(
    engine: AsyncEngine,
    *,
    actor: str,
    action: str,
    target: str,
    detail: dict[str, Any] | None = None,
    now: int,
) -> None:
    async with engine.begin() as conn:
        await write_audit_in_tx(
            conn,
            actor=actor,
            action=action,
            target=target,
            detail=detail,
            now=now,
        )
