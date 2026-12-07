"""Tests for atomic daily quota reservation, concurrency, and Asia/Shanghai midnight reset."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from app.services.access import AccessDenied, AccessGranted
from app.timeutil import usage_date


async def test_daily_quota_limit_enforced(make_services):
    svc = await make_services(DAILY_LIMIT_TRIAL=3)
    ident = await svc.identity.get_or_create("telegram", "u_quota_1", "Alice")

    for i in range(1, 4):
        res = await svc.access.authorize_and_reserve(ident.id)
        assert isinstance(res, AccessGranted)
        assert res.used_count == i

    denied = await svc.access.authorize_and_reserve(ident.id)
    assert isinstance(denied, AccessDenied)
    assert denied.reason == "quota_exceeded"
    assert denied.used == 3
    assert denied.limit == 3


async def test_daily_quota_concurrent_no_overshoot(make_services):
    svc = await make_services(DAILY_LIMIT_TRIAL=5)
    ident = await svc.identity.get_or_create("telegram", "u_conc", "Bob")

    results = await asyncio.gather(
        *[svc.access.authorize_and_reserve(ident.id) for _ in range(20)]
    )
    granted = [r for r in results if isinstance(r, AccessGranted)]
    denied = [r for r in results if isinstance(r, AccessDenied)]
    assert len(granted) == 5
    assert len(denied) == 15
    assert all(d.reason == "quota_exceeded" for d in denied)


async def test_asia_shanghai_midnight_boundary(make_services, clock):
    # 2026-12-08 23:59:00 Asia/Shanghai == 2026-12-08 15:59:00 UTC
    ts_before = int(datetime(2026, 12, 8, 15, 59, 0, tzinfo=timezone.utc).timestamp())
    # 2026-12-09 00:01:00 Asia/Shanghai == 2026-12-08 16:01:00 UTC (same UTC date!)
    ts_after = int(datetime(2026, 12, 8, 16, 1, 0, tzinfo=timezone.utc).timestamp())

    assert datetime.fromtimestamp(ts_before, tz=timezone.utc).date() == datetime.fromtimestamp(
        ts_after, tz=timezone.utc
    ).date()
    assert usage_date(ts_before, "Asia/Shanghai") == "2026-12-08"
    assert usage_date(ts_after, "Asia/Shanghai") == "2026-12-09"

    clock.ts = ts_before
    svc = await make_services(DAILY_LIMIT_TRIAL=2)
    ident = await svc.identity.get_or_create("discord", "dc_tz", "TzUser")

    assert isinstance(await svc.access.authorize_and_reserve(ident.id), AccessGranted)
    assert isinstance(await svc.access.authorize_and_reserve(ident.id), AccessGranted)
    full = await svc.access.authorize_and_reserve(ident.id)
    assert isinstance(full, AccessDenied) and full.reason == "quota_exceeded"

    # Cross Asia/Shanghai midnight (still same UTC date) -> quota resets cleanly
    clock.ts = ts_after
    next_day = await svc.access.authorize_and_reserve(ident.id)
    assert isinstance(next_day, AccessGranted)
    assert next_day.usage_date == "2026-12-09"
    assert next_day.used_count == 1
