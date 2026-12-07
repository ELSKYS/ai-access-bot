"""Pure entitlement state machine.

Evaluation order (first match wins):
1. Banned (either identity or user) -> BANNED
2. Active subscription (now < subscription_until) -> SUBSCRIPTION (PAID tier)
3. Positive points balance (points_balance > 0) -> POINTS (PAID tier)
4. Active trial (trial_started_at is not None and now < trial_ends_at) -> TRIAL (FREE tier)
5. Never trialed (trial_started_at is None) -> START_TRIAL (FREE tier)
6. Otherwise -> EXPIRED
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Tier(str, Enum):
    FREE = "free"
    PAID = "paid"


class DecisionKind(str, Enum):
    BANNED = "banned"
    SUBSCRIPTION = "subscription"
    POINTS = "points"
    TRIAL = "trial"
    START_TRIAL = "start_trial"
    EXPIRED = "expired"


@dataclass(frozen=True)
class Decision:
    kind: DecisionKind
    tier: Tier | None
    daily_limit: int


def decide(
    *,
    identity_banned: bool,
    user_banned: bool,
    now: int,
    subscription_until: int | None,
    points_balance: int,
    trial_started_at: int | None,
    trial_ends_at: int | None,
    daily_limit_trial: int,
    daily_limit_paid: int,
    daily_limit_override: int | None = None,
) -> Decision:
    if identity_banned or user_banned:
        return Decision(kind=DecisionKind.BANNED, tier=None, daily_limit=0)

    def _limit(base: int) -> int:
        val = daily_limit_override if daily_limit_override is not None else base
        return max(0, val)

    if subscription_until is not None and now < subscription_until:
        return Decision(
            kind=DecisionKind.SUBSCRIPTION,
            tier=Tier.PAID,
            daily_limit=_limit(daily_limit_paid),
        )

    if points_balance > 0:
        return Decision(
            kind=DecisionKind.POINTS,
            tier=Tier.PAID,
            daily_limit=_limit(daily_limit_paid),
        )

    if trial_started_at is not None and trial_ends_at is not None and now < trial_ends_at:
        return Decision(
            kind=DecisionKind.TRIAL,
            tier=Tier.FREE,
            daily_limit=_limit(daily_limit_trial),
        )

    if trial_started_at is None:
        return Decision(
            kind=DecisionKind.START_TRIAL,
            tier=Tier.FREE,
            daily_limit=_limit(daily_limit_trial),
        )

    return Decision(kind=DecisionKind.EXPIRED, tier=None, daily_limit=0)
