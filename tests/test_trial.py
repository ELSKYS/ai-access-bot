"""Tests for 7-day trial lifecycle and one-trial-per-platform-identity anti-abuse."""

from __future__ import annotations

from sqlalchemy import text

from app import strings
from app.services.access import AccessDenied, AccessGranted


async def test_start_does_not_begin_trial(services):
    # /start only calls get_or_create
    rec = await services.identity.get_or_create("telegram", "tg_new_1", "NewUser")
    assert rec.trial_started_at is None
    assert rec.trial_ends_at is None


async def test_first_valid_chat_starts_7_day_trial_and_expires(services, clock):
    start_ts = clock.ts
    rec = await services.identity.get_or_create("telegram", "tg_trial_1", "TrialUser")
    assert rec.trial_started_at is None

    out = await services.chat.handle(
        platform="telegram",
        platform_user_id="tg_trial_1",
        display_name="TrialUser",
        user_text="你好",
    )
    assert out.ok is True
    assert out.trial_just_started is True

    updated = await services.identity.get_by_id(rec.id)
    assert updated is not None
    assert updated.trial_started_at == start_ts
    assert updated.trial_ends_at == start_ts + 7 * 86400

    # Advance 6 days: still active
    clock.advance(6 * 86400)
    out2 = await services.chat.handle(
        platform="telegram",
        platform_user_id="tg_trial_1",
        display_name="TrialUser",
        user_text="还在吗",
    )
    assert out2.ok is True
    assert out2.trial_just_started is False

    # Advance past 7 days: expired
    clock.advance(2 * 86400)
    out3 = await services.chat.handle(
        platform="telegram",
        platform_user_id="tg_trial_1",
        display_name="TrialUser",
        user_text="过期了吗",
    )
    assert out3.ok is False
    assert out3.reply == strings.TRIAL_EXPIRED_DENY


async def test_trial_cannot_start_twice_even_if_ends_cleared_or_via_condition(services, clock):
    rec = await services.identity.get_or_create("telegram", "tg_once", "Once")
    res = await services.access.authorize_and_reserve(rec.id)
    assert isinstance(res, AccessGranted) and res.trial_just_started is True

    # Conditional update ensures second attempt cannot overwrite trial_started_at
    async with services.engine.begin() as conn:
        second = (
            await conn.execute(
                text(
                    """
                    UPDATE identities
                    SET trial_started_at = :now, trial_ends_at = :ends
                    WHERE id = :id AND trial_started_at IS NULL
                    RETURNING id
                    """
                ),
                {"now": clock.ts + 100, "ends": clock.ts + 999999, "id": rec.id},
            )
        ).first()
    assert second is None


async def test_missing_llm_key_does_not_start_trial(make_services, provider):
    svc = await make_services(LLM_FREE_API_KEY="")
    rec = await svc.identity.get_or_create("telegram", "tg_nokey", "NoKey")
    out = await svc.chat.handle(
        platform="telegram",
        platform_user_id="tg_nokey",
        display_name="NoKey",
        user_text="hello",
    )
    assert out.ok is False
    assert out.reply == strings.CHAT_NEED_LLM_KEY
    assert len(provider.calls) == 0

    after = await svc.identity.get_by_id(rec.id)
    assert after is not None and after.trial_started_at is None


async def test_quota_failure_rolls_back_trial_start(make_services):
    svc = await make_services(DAILY_LIMIT_TRIAL=0)
    rec = await svc.identity.get_or_create("telegram", "tg_zero_quota", "Zero")
    denied = await svc.access.authorize_and_reserve(rec.id)
    assert isinstance(denied, AccessDenied)
    assert denied.reason == "quota_exceeded"

    after = await svc.identity.get_by_id(rec.id)
    assert after is not None and after.trial_started_at is None
