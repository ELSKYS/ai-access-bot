"""One-time peppered-hash redeem code generation and atomic redemption."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import strings
from app.config import Settings
from app.security import gen_redeem_code, hmac_hash
from app.services.audit import write_audit_in_tx
from app.services.identity import IdentityRecord
from app.services.payments import grant_sku_in_tx
from app.services.ratelimit import RateLimitService
from app.timeutil import fmt_local, now_ts


@dataclass(frozen=True)
class RedeemResult:
    ok: bool
    message: str


class RedeemService:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        ratelimit: RateLimitService,
        clock: Callable[[], int] = now_ts,
    ):
        self.engine = engine
        self.settings = settings
        self.ratelimit = ratelimit
        self.clock = clock

    async def generate(
        self,
        *,
        sku: str,
        count: int,
        actor: str,
        expires_at: int | None = None,
    ) -> list[str]:
        if sku not in ("monthly", "points"):
            raise ValueError(f"Unsupported SKU: {sku}")
        if count < 1 or count > 20:
            raise ValueError("count must be between 1 and 20")

        now = self.clock()
        codes: list[str] = []
        async with self.engine.begin() as conn:
            for _ in range(count):
                plain = gen_redeem_code(self.settings.redeem_code_prefix)
                hashed = hmac_hash(self.settings.code_pepper, plain)
                await conn.execute(
                    text(
                        """
                        INSERT INTO redeem_codes (code_hash, sku, created_by, created_at, expires_at)
                        VALUES (:h, :sku, :actor, :now, :exp)
                        """
                    ),
                    {
                        "h": hashed,
                        "sku": sku,
                        "actor": actor,
                        "now": now,
                        "exp": expires_at,
                    },
                )
                codes.append(plain)
            await write_audit_in_tx(
                conn,
                actor=actor,
                action="gencode",
                target=f"sku:{sku}",
                detail={"count": count, "expires_at": expires_at},
                now=now,
            )
        return codes

    async def redeem(self, identity: IdentityRecord, raw_code: str) -> RedeemResult:
        if identity.is_banned or identity.user_is_banned:
            return RedeemResult(ok=False, message=strings.BANNED_DENY)

        allowed = await self.ratelimit.hit(
            f"redeem:{identity.platform}:{identity.platform_user_id}",
            max_attempts=self.settings.redeem_max_attempts,
            window_seconds=self.settings.rate_limit_window_seconds,
        )
        if not allowed:
            return RedeemResult(ok=False, message=strings.REDEEM_RATE_LIMITED)

        clean = raw_code.strip()
        if not clean:
            return RedeemResult(ok=False, message=strings.REDEEM_INVALID)

        code_hash = hmac_hash(self.settings.code_pepper, clean)
        now = self.clock()

        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        UPDATE redeem_codes
                        SET redeemed_at = :now, redeemed_by_user_id = :uid
                        WHERE code_hash = :h
                          AND redeemed_at IS NULL
                          AND (expires_at IS NULL OR expires_at > :now)
                        RETURNING id, sku
                        """
                    ),
                    {"now": now, "uid": identity.user_id, "h": code_hash},
                )
            ).mappings().first()

            if row is None:
                return RedeemResult(ok=False, message=strings.REDEEM_INVALID)

            sku = str(row["sku"])
            grant = await grant_sku_in_tx(
                conn,
                engine=self.engine,
                user_id=identity.user_id,
                sku=sku,
                now=now,
                settings=self.settings,
                reason="redeem_code",
                ref=f"redeem:{row['id']}",
            )

        if grant.sku == "monthly":
            return RedeemResult(
                ok=True,
                message=strings.REDEEM_OK_MONTHLY.format(
                    until=fmt_local(grant.subscription_until, self.settings.timezone)
                ),
            )
        return RedeemResult(
            ok=True,
            message=strings.REDEEM_OK_POINTS.format(
                points=grant.points_added,
                balance=grant.points_balance,
            ),
        )
