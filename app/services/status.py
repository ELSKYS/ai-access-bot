"""User status formatting service (keeps handlers free of direct DB access)."""

from __future__ import annotations

from typing import Callable

from app import strings
from app.config import Settings
from app.domain.entitlement import DecisionKind, Tier, decide
from app.services.identity import IdentityService
from app.services.quota import QuotaService
from app.timeutil import fmt_local, now_ts, usage_date


class StatusService:
    def __init__(
        self,
        *,
        settings: Settings,
        identity: IdentityService,
        quota: QuotaService,
        clock: Callable[[], int] = now_ts,
    ):
        self.settings = settings
        self.identity = identity
        self.quota = quota
        self.clock = clock

    async def format_status(
        self,
        *,
        platform: str,
        platform_user_id: str,
        display_name: str | None = None,
    ) -> str:
        rec = await self.identity.get_or_create(platform, platform_user_id, display_name)
        now = self.clock()
        day = usage_date(now, self.settings.timezone)
        used = await self.quota.get_used(rec.user_id, day)
        decision = decide(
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
        tz = self.settings.timezone
        lines = [strings.STATUS_HEADER.format(user_id=rec.user_id)]
        if decision.kind == DecisionKind.BANNED:
            lines.append(strings.STATUS_BANNED)
            return "\n".join(lines)

        if rec.trial_started_at is None:
            lines.append(strings.STATUS_TRIAL_NEW.format(trial_days=self.settings.trial_days))
        elif rec.trial_ends_at is not None and now < rec.trial_ends_at:
            lines.append(strings.STATUS_TRIAL_ACTIVE.format(until=fmt_local(rec.trial_ends_at, tz)))
        else:
            lines.append(strings.STATUS_TRIAL_EXPIRED.format(until=fmt_local(rec.trial_ends_at, tz)))

        if rec.subscription_until is not None and now < rec.subscription_until:
            lines.append(strings.STATUS_SUB_ACTIVE.format(until=fmt_local(rec.subscription_until, tz)))
        else:
            lines.append(strings.STATUS_SUB_NONE)

        lines.append(strings.STATUS_POINTS.format(points=rec.points_balance))
        lines.append(
            strings.STATUS_QUOTA.format(used=used, limit=decision.daily_limit, usage_date=day)
        )
        if decision.tier == Tier.PAID:
            lines.append(strings.STATUS_TIER_PAID)
        elif decision.tier == Tier.FREE:
            lines.append(strings.STATUS_TIER_FREE)
        else:
            lines.append(strings.STATUS_TIER_NONE)
        return "\n".join(lines)
