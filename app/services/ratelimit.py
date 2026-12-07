"""Fixed-window atomic rate limiter stored in SQL."""

from __future__ import annotations

from typing import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.timeutil import now_ts


class RateLimitService:
    def __init__(self, engine: AsyncEngine, clock: Callable[[], int] = now_ts):
        self.engine = engine
        self.clock = clock

    async def hit(self, key: str, *, max_attempts: int, window_seconds: int) -> bool:
        """Increment counter in current window. Returns True if allowed, False if exceeded."""
        if max_attempts <= 0:
            return False
        now = self.clock()
        window_start = now - (now % max(1, window_seconds))
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO rate_limits (key, window_start, count)
                        VALUES (:key, :ws, 1)
                        ON CONFLICT (key, window_start)
                        DO UPDATE SET count = rate_limits.count + 1
                        WHERE rate_limits.count < :max_attempts
                        RETURNING count
                        """
                    ),
                    {"key": key, "ws": window_start, "max_attempts": max_attempts},
                )
            ).first()
            return row is not None
