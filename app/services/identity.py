"""Platform identity and canonical user management."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.timeutil import now_ts


@dataclass(frozen=True)
class IdentityRecord:
    id: int
    user_id: int
    platform: str
    platform_user_id: str
    display_name: str | None
    is_banned: bool
    trial_started_at: int | None
    trial_ends_at: int | None
    user_is_banned: bool
    subscription_until: int | None
    points_balance: int
    daily_limit_override: int | None


_SELECT_BASE = """
SELECT
    i.id,
    i.user_id,
    i.platform,
    i.platform_user_id,
    i.display_name,
    i.is_banned,
    i.trial_started_at,
    i.trial_ends_at,
    u.is_banned AS user_is_banned,
    u.subscription_until,
    u.points_balance,
    u.daily_limit_override
FROM identities i
JOIN users u ON u.id = i.user_id
"""


def row_to_identity(row) -> IdentityRecord:
    return IdentityRecord(
        id=int(row["id"]),
        user_id=int(row["user_id"]),
        platform=str(row["platform"]),
        platform_user_id=str(row["platform_user_id"]),
        display_name=row["display_name"],
        is_banned=bool(row["is_banned"]),
        trial_started_at=int(row["trial_started_at"]) if row["trial_started_at"] is not None else None,
        trial_ends_at=int(row["trial_ends_at"]) if row["trial_ends_at"] is not None else None,
        user_is_banned=bool(row["user_is_banned"]),
        subscription_until=int(row["subscription_until"]) if row["subscription_until"] is not None else None,
        points_balance=int(row["points_balance"]),
        daily_limit_override=int(row["daily_limit_override"]) if row["daily_limit_override"] is not None else None,
    )


class _RaceConflict(Exception):
    pass


class IdentityService:
    def __init__(self, engine: AsyncEngine, clock: Callable[[], int] = now_ts):
        self.engine = engine
        self.clock = clock

    async def get_by_platform(self, platform: str, platform_user_id: str) -> IdentityRecord | None:
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(
                    text(_SELECT_BASE + " WHERE i.platform = :p AND i.platform_user_id = :pid"),
                    {"p": platform, "pid": str(platform_user_id)},
                )
            ).mappings().first()
            return row_to_identity(row) if row else None

    async def get_by_id(self, identity_id: int) -> IdentityRecord | None:
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(
                    text(_SELECT_BASE + " WHERE i.id = :id"),
                    {"id": identity_id},
                )
            ).mappings().first()
            return row_to_identity(row) if row else None

    async def get_or_create(
        self,
        platform: str,
        platform_user_id: str,
        display_name: str | None = None,
    ) -> IdentityRecord:
        pid = str(platform_user_id)
        existing = await self.get_by_platform(platform, pid)
        if existing is not None:
            if display_name and display_name != existing.display_name:
                async with self.engine.begin() as conn:
                    await conn.execute(
                        text("UPDATE identities SET display_name = :dn WHERE id = :id"),
                        {"dn": display_name, "id": existing.id},
                    )
                existing = await self.get_by_id(existing.id) or existing
            return existing

        now = self.clock()
        try:
            async with self.engine.begin() as conn:
                user_id = (
                    await conn.execute(
                        text("INSERT INTO users (created_at) VALUES (:now) RETURNING id"),
                        {"now": now},
                    )
                ).scalar_one()
                identity_id = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO identities (
                                user_id, platform, platform_user_id, display_name, created_at
                            ) VALUES (:uid, :p, :pid, :dn, :now)
                            ON CONFLICT (platform, platform_user_id) DO NOTHING
                            RETURNING id
                            """
                        ),
                        {
                            "uid": user_id,
                            "p": platform,
                            "pid": pid,
                            "dn": display_name,
                            "now": now,
                        },
                    )
                ).scalar_one_or_none()
                if identity_id is None:
                    # Roll back orphan user if another request inserted the identity first
                    raise _RaceConflict()
        except _RaceConflict:
            pass

        rec = await self.get_by_platform(platform, pid)
        assert rec is not None
        return rec
