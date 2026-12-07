"""Atomic daily quota reservation using Asia/Shanghai calendar days."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


class QuotaService:
    def __init__(self, engine: AsyncEngine):
        self.engine = engine

    async def reserve_in_tx(
        self,
        conn: AsyncConnection,
        *,
        user_id: int,
        usage_date: str,
        limit: int,
    ) -> int | None:
        """Atomically increment daily_usage if count < limit. Returns new count or None if full."""
        if limit <= 0:
            return None
        row = (
            await conn.execute(
                text(
                    """
                    INSERT INTO daily_usage (user_id, usage_date, count)
                    VALUES (:uid, :udate, 1)
                    ON CONFLICT (user_id, usage_date)
                    DO UPDATE SET count = daily_usage.count + 1
                    WHERE daily_usage.count < :limit
                    RETURNING count
                    """
                ),
                {"uid": user_id, "udate": usage_date, "limit": limit},
            )
        ).first()
        return int(row[0]) if row is not None else None

    async def get_used(self, user_id: int, usage_date: str) -> int:
        async with self.engine.connect() as conn:
            return await self.get_used_in_tx(conn, user_id=user_id, usage_date=usage_date)

    async def get_used_in_tx(
        self,
        conn: AsyncConnection,
        *,
        user_id: int,
        usage_date: str,
    ) -> int:
        val = (
            await conn.execute(
                text(
                    "SELECT count FROM daily_usage WHERE user_id = :uid AND usage_date = :udate"
                ),
                {"uid": user_id, "udate": usage_date},
            )
        ).scalar_one_or_none()
        return int(val) if val is not None else 0
