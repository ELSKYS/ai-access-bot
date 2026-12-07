"""Tests for cross-platform binding codes, merge rules, trial preservation, conflict rejection, and shared quota."""

from __future__ import annotations

from sqlalchemy import text

from app import strings
from app.services.access import AccessDenied, AccessGranted


async def test_unpaid_user_cannot_create_bind_code(services):
    tg = await services.identity.get_or_create("telegram", "tg_free", "Free")
    res = await services.binding.create(tg)
    assert res.ok is False
    assert res.message == strings.BIND_NEED_PAID


async def test_bind_merge_preserves_trial_merges_memory_and_shares_quota(make_services, clock):
    svc = await make_services(DAILY_LIMIT_PAID=5)
    tg = await svc.identity.get_or_create("telegram", "tg_paid", "TgPaid")
    dc = await svc.identity.get_or_create("discord", "dc_target", "DcTarget")

    # Give Telegram user a monthly subscription
    await svc.admin.set_subscription(actor="tg:999001", user_id=tg.user_id, days=30)

    # Discord user already used trial earlier and saved memory
    dc_access = await svc.access.authorize_and_reserve(dc.id)
    assert isinstance(dc_access, AccessGranted)
    dc_after_trial = await svc.identity.get_by_id(dc.id)
    assert dc_after_trial is not None and dc_after_trial.trial_started_at is not None
    orig_trial_start = dc_after_trial.trial_started_at
    orig_trial_end = dc_after_trial.trial_ends_at
    await svc.memory.remember(dc.user_id, "喜欢简短回答")
    await svc.memory.append_exchange(dc.user_id, "你好", "你好！")

    # Refresh tg identity with paid sub and create bind code
    tg = await svc.identity.get_by_id(tg.id)
    assert tg is not None
    created = await svc.binding.create(tg)
    assert created.ok is True and created.code is not None

    # Code stored hashed, not plaintext
    async with svc.engine.connect() as conn:
        h_row = (await conn.execute(text("SELECT code_hash FROM binding_codes"))).scalar_one()
    assert h_row != created.code

    # Discord redeems bind code
    redeemed = await svc.binding.redeem(dc_after_trial, created.code)
    assert redeemed.ok is True
    assert redeemed.message == strings.BIND_OK

    # Code cannot be reused
    reuse = await svc.binding.redeem(dc_after_trial, created.code)
    assert reuse.ok is False and reuse.message == strings.BIND_INVALID

    # Discord identity now points to Telegram canonical user AND keeps its original trial timestamps
    dc_merged = await svc.identity.get_by_id(dc.id)
    assert dc_merged is not None
    assert dc_merged.user_id == tg.user_id
    assert dc_merged.trial_started_at == orig_trial_start
    assert dc_merged.trial_ends_at == orig_trial_end

    # Memory migrated to issuer user
    snap = await svc.memory.show(tg.user_id)
    assert "喜欢简短回答" in snap.preferences
    assert snap.recent_count == 2

    # Shared daily quota (PAID limit = 5 across both platforms)
    for _ in range(3):
        assert isinstance(await svc.access.authorize_and_reserve(tg.id), AccessGranted)
    for _ in range(2):
        assert isinstance(await svc.access.authorize_and_reserve(dc_merged.id), AccessGranted)
    over = await svc.access.authorize_and_reserve(tg.id)
    assert isinstance(over, AccessDenied) and over.reason == "quota_exceeded"


async def test_bind_rejects_expired_same_platform_and_paid_conflict(services, clock):
    tg1 = await services.identity.get_or_create("telegram", "tg_1", "T1")
    tg2 = await services.identity.get_or_create("telegram", "tg_2", "T2")
    dc_paid = await services.identity.get_or_create("discord", "dc_paid", "DP")

    await services.admin.set_subscription(actor="tg:999001", user_id=tg1.user_id, days=30)
    await services.admin.adjust_points(actor="dc:888001", user_id=dc_paid.user_id, delta=50)

    tg1 = await services.identity.get_by_id(tg1.id)
    dc_paid = await services.identity.get_by_id(dc_paid.id)
    assert tg1 is not None and dc_paid is not None

    c1 = await services.binding.create(tg1)
    assert c1.ok and c1.code

    # Same platform rejected (and code remains unused because transaction rolled back)
    same = await services.binding.redeem(tg2, c1.code)
    assert same.ok is False and same.message == strings.BIND_SAME_PLATFORM

    # Paid target conflict rejected and target user untouched
    conflict = await services.binding.redeem(dc_paid, c1.code)
    assert conflict.ok is False and conflict.message == strings.BIND_CONFLICT
    dc_check = await services.identity.get_by_id(dc_paid.id)
    assert dc_check is not None and dc_check.user_id == dc_paid.user_id

    # Expiry check
    clock.advance(services.settings.bind_code_ttl_minutes * 60 + 1)
    dc_free = await services.identity.get_or_create("discord", "dc_free", "DF")
    expired = await services.binding.redeem(dc_free, c1.code)
    assert expired.ok is False and expired.message == strings.BIND_INVALID
