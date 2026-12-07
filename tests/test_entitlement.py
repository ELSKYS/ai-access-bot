"""Unit tests for the pure entitlement state machine."""

from __future__ import annotations

from app.domain.entitlement import DecisionKind, Tier, decide


def test_banned_beats_everything():
    now = 1_000_000
    d1 = decide(
        identity_banned=True,
        user_banned=False,
        now=now,
        subscription_until=now + 1000,
        points_balance=500,
        trial_started_at=now - 10,
        trial_ends_at=now + 1000,
        daily_limit_trial=40,
        daily_limit_paid=120,
    )
    assert d1.kind == DecisionKind.BANNED
    assert d1.tier is None

    d2 = decide(
        identity_banned=False,
        user_banned=True,
        now=now,
        subscription_until=now + 1000,
        points_balance=500,
        trial_started_at=None,
        trial_ends_at=None,
        daily_limit_trial=40,
        daily_limit_paid=120,
    )
    assert d2.kind == DecisionKind.BANNED


def test_subscription_beats_points_and_trial():
    now = 1_000_000
    d = decide(
        identity_banned=False,
        user_banned=False,
        now=now,
        subscription_until=now + 10,
        points_balance=100,
        trial_started_at=now - 10,
        trial_ends_at=now + 100,
        daily_limit_trial=40,
        daily_limit_paid=120,
    )
    assert d.kind == DecisionKind.SUBSCRIPTION
    assert d.tier == Tier.PAID
    assert d.daily_limit == 120


def test_points_beat_trial_and_use_paid_tier():
    now = 1_000_000
    d = decide(
        identity_banned=False,
        user_banned=False,
        now=now,
        subscription_until=now - 1,  # expired
        points_balance=10,
        trial_started_at=now - 10,
        trial_ends_at=now + 100,
        daily_limit_trial=40,
        daily_limit_paid=120,
    )
    assert d.kind == DecisionKind.POINTS
    assert d.tier == Tier.PAID
    assert d.daily_limit == 120


def test_active_trial_uses_free_tier():
    now = 1_000_000
    d = decide(
        identity_banned=False,
        user_banned=False,
        now=now,
        subscription_until=None,
        points_balance=0,
        trial_started_at=now - 100,
        trial_ends_at=now + 100,
        daily_limit_trial=40,
        daily_limit_paid=120,
    )
    assert d.kind == DecisionKind.TRIAL
    assert d.tier == Tier.FREE
    assert d.daily_limit == 40


def test_new_identity_triggers_start_trial():
    now = 1_000_000
    d = decide(
        identity_banned=False,
        user_banned=False,
        now=now,
        subscription_until=None,
        points_balance=0,
        trial_started_at=None,
        trial_ends_at=None,
        daily_limit_trial=40,
        daily_limit_paid=120,
    )
    assert d.kind == DecisionKind.START_TRIAL
    assert d.tier == Tier.FREE


def test_expired_trial_without_paid_is_denied():
    now = 1_000_000
    d = decide(
        identity_banned=False,
        user_banned=False,
        now=now,
        subscription_until=None,
        points_balance=0,
        trial_started_at=now - 200,
        trial_ends_at=now,  # boundary: now < ends_at is False
        daily_limit_trial=40,
        daily_limit_paid=120,
    )
    assert d.kind == DecisionKind.EXPIRED
    assert d.tier is None


def test_daily_limit_override_applies():
    now = 1_000_000
    d = decide(
        identity_banned=False,
        user_banned=False,
        now=now,
        subscription_until=None,
        points_balance=0,
        trial_started_at=now - 10,
        trial_ends_at=now + 100,
        daily_limit_trial=40,
        daily_limit_paid=120,
        daily_limit_override=77,
    )
    assert d.daily_limit == 77
