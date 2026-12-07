"""Chat orchestration service shared by Telegram and Discord bots."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import strings
from app.config import Settings
from app.domain.entitlement import DecisionKind, Tier, decide
from app.services.access import AccessDenied, AccessService
from app.services.identity import IdentityService
from app.services.llm import LLMError, LLMService
from app.services.memory import MemoryService
from app.timeutil import now_ts


@dataclass(frozen=True)
class ChatOutcome:
    ok: bool
    reply: str
    tier_used: Tier | None = None
    fallback_used: bool = False
    trial_just_started: bool = False


class ChatService:
    def __init__(
        self,
        *,
        engine: AsyncEngine,
        settings: Settings,
        identity: IdentityService,
        access: AccessService,
        memory: MemoryService,
        llm: LLMService,
        clock: Callable[[], int] = now_ts,
    ):
        self.engine = engine
        self.settings = settings
        self.identity = identity
        self.access = access
        self.memory = memory
        self.llm = llm
        self.clock = clock

    async def handle(
        self,
        *,
        platform: str,
        platform_user_id: str,
        display_name: str | None,
        user_text: str,
    ) -> ChatOutcome:
        clean_text = user_text.strip()
        if not clean_text:
            return ChatOutcome(ok=False, reply=strings.CHAT_EMPTY_INPUT)

        rec = await self.identity.get_or_create(platform, platform_user_id, display_name)

        # Pre-check LLM availability before opening a trial or burning daily quota
        now = self.clock()
        preview = decide(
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
        if preview.kind == DecisionKind.BANNED:
            return ChatOutcome(ok=False, reply=strings.BANNED_DENY)
        if preview.kind == DecisionKind.EXPIRED:
            return ChatOutcome(ok=False, reply=strings.TRIAL_EXPIRED_DENY)
        if preview.tier == Tier.FREE and not self.llm.is_configured(Tier.FREE):
            return ChatOutcome(ok=False, reply=strings.CHAT_NEED_LLM_KEY)
        if preview.tier == Tier.PAID and not self.llm.is_configured(Tier.PAID):
            can_fallback = (
                self.settings.llm_paid_failure_policy == "fallback_notice"
                and self.llm.is_configured(Tier.FREE)
            )
            if not can_fallback:
                return ChatOutcome(ok=False, reply=strings.CHAT_NEED_LLM_KEY)

        # Single transaction: start trial if needed + reserve daily quota
        gate = await self.access.authorize_and_reserve(rec.id)
        if isinstance(gate, AccessDenied):
            if gate.reason == "banned":
                return ChatOutcome(ok=False, reply=strings.BANNED_DENY)
            if gate.reason == "expired":
                return ChatOutcome(ok=False, reply=strings.TRIAL_EXPIRED_DENY)
            return ChatOutcome(
                ok=False,
                reply=strings.QUOTA_EXCEEDED_DENY.format(
                    used=gate.used,
                    limit=gate.limit,
                    usage_date=gate.usage_date,
                ),
            )

        assert gate.decision.tier is not None
        messages = await self.memory.build_messages(gate.identity.user_id, clean_text)

        try:
            llm_res = await self.llm.complete(
                user_id=gate.identity.user_id,
                tier=gate.decision.tier,
                messages=messages,
            )
        except LLMError:
            return ChatOutcome(ok=False, reply=strings.CHAT_ERROR)

        # Deduct points ONLY after successful paid-tier model completion (no deduction on fallback)
        if gate.decision.kind == DecisionKind.POINTS and not llm_res.fallback_used:
            cost = self.settings.points_per_reply
            deduct_ts = self.clock()
            async with self.engine.begin() as conn:
                updated = (
                    await conn.execute(
                        text(
                            """
                            UPDATE users
                            SET points_balance = points_balance - :cost
                            WHERE id = :uid AND points_balance >= :cost
                            RETURNING points_balance
                            """
                        ),
                        {"cost": cost, "uid": gate.identity.user_id},
                    )
                ).first()
                if updated is not None:
                    await conn.execute(
                        text(
                            """
                            INSERT INTO points_ledger (user_id, delta, reason, ref, created_at)
                            VALUES (:uid, :delta, 'chat', :ref, :now)
                            """
                        ),
                        {
                            "uid": gate.identity.user_id,
                            "delta": -cost,
                            "ref": llm_res.model,
                            "now": deduct_ts,
                        },
                    )

        await self.memory.append_exchange(gate.identity.user_id, clean_text, llm_res.text)

        reply = llm_res.text
        if llm_res.fallback_used:
            reply = strings.CHAT_PAID_FALLBACK_NOTICE + reply

        return ChatOutcome(
            ok=True,
            reply=reply,
            tier_used=llm_res.tier_used,
            fallback_used=llm_res.fallback_used,
            trial_just_started=gate.trial_just_started,
        )
