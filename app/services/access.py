"""Single-transaction access check, conditional trial start, and quota reservation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.db.engine import for_update
from app.domain.entitlement import Decision, DecisionKind, decide
from app.services.identity import IdentityRecord, row_to_identity
from app.services.quota import QuotaService
from app.timeutil import now_ts, usage_date


@dataclass(frozen=True)
class AccessGranted:
    decision: Decision
    identity: IdentityRecord
    usage_date: str
    used_count: int
    trial_just_started: bool


@dataclass(frozen=True)
class AccessDenied:
    reason: str  # "banned" | "expired" | "quota_exceeded"
    used: int = 0
    limit: int = 0
    usage_date: str = ""


class _QuotaRollback(Exception):
    def __init__(self, used: int, limit: int, day: str):
        self.used = used
        self.limit = limit
        self.day = day


_LOCK_SELECT = """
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
WHERE i.id = :id
"""


class AccessService:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        quota: QuotaService,
        clock: Callable[[], int] = now_ts,
    ):
        self.engine = engine
        self.settings = settings
        self.quota = quota
        self.clock = clock

    async def authorize_and_reserve(self, identity_id: int) -> AccessGranted | AccessDenied:
        now = self.clock()
        day = usage_date(now, self.settings.timezone)
        lock_clause = for_update(self.engine)

        try:
            async with self.engine.begin() as conn:
                row = (
                    await conn.execute(text(_LOCK_SELECT + lock_clause), {"id": identity_id})
                ).mappings().first()
                if row is None:
                    raise ValueError(f"Unknown identity_id={identity_id}")
                rec = row_to_identity(row)
                decision = self._decide_for(rec, now)

                if decision.kind == DecisionKind.BANNED:
                    return AccessDenied(reason="banned")
                if decision.kind == DecisionKind.EXPIRED:
                    return AccessDenied(reason="expired")

                trial_just_started = False
                if decision.kind == DecisionKind.START_TRIAL:
                    ends_at = now + self.settings.trial_days * 86400
                    updated = (
                        await conn.execute(
                            text(
                                """
                                UPDATE identities
                                SET trial_started_at = :now, trial_ends_at = :ends
                                WHERE id = :id AND trial_started_at IS NULL
                                RETURNING id
                                """
                            ),
                            {"now": now, "ends": ends_at, "id": identity_id},
                        )
                    ).first()
                    if updated is not None:
                        trial_just_started = True
                    # Re-read locked row so trial fields and decision are exact
                    row = (
                        await conn.execute(text(_LOCK_SELECT + lock_clause), {"id": identity_id})
                    ).mappings().first()
                    rec = row_to_identity(row)
                    decision = self._decide_for(rec, now)
                    if decision.kind == DecisionKind.BANNED:
                        return AccessDenied(reason="banned")
                    if decision.kind == DecisionKind.EXPIRED:
                        return AccessDenied(reason="expired")

                new_count = await self.quota.reserve_in_tx(
                    conn,
                    user_id=rec.user_id,
                    usage_date=day,
                    limit=decision.daily_limit,
                )
                if new_count is None:
                    used = await self.quota.get_used_in_tx(
                        conn, user_id=rec.user_id, usage_date=day
                    )
                    # Roll back transaction so trial_started_at is not committed if quota was 0
                    raise _QuotaRollback(used=used, limit=decision.daily_limit, day=day)

                return AccessGranted(
                    decision=decision,
                    identity=rec,
                    usage_date=day,
                    used_count=new_count,
                    trial_just_started=trial_just_started,
                )
        except _QuotaRollback as exc:
            return AccessDenied(
                reason="quota_exceeded",
                used=exc.used,
                limit=exc.limit,
                usage_date=exc.day,
            )

    def _decide_for(self, rec: IdentityRecord, now: int) -> Decision:
        return decide(
            identity_banned=rec.is_banned,
            user_banned=rec.user_is_banned,
            now=now,
            subscription_until=rec.subscription_until,
            points_balance=rec.points_balance,
            trial_started_at=rec.trial_started_at,
            trial_ends_at=rec.trial_ends_at,
            daily_limit_trial=self.settings.daily_limit_trial,
            daily_limit_paid=self.settings.daily_limit_paid,
            daily_limit_override=rec.daily_limit_override,
        )
