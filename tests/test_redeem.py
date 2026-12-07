"""Tests for one-time peppered-hash redeem codes, concurrency, and rate limiting."""

from __future__ import annotations

import asyncio

from sqlalchemy import text

from app import strings


async def test_redeem_code_hashed_at_rest_and_one_time(services):
    codes = await services.admin.gen_codes(actor="dc:888001", sku="points", count=1)
    assert len(codes) == 1
    plain = codes[0]

    async with services.engine.connect() as conn:
        row = (
            await conn.execute(text("SELECT code_hash FROM redeem_codes"))
        ).mappings().first()
    assert row is not None
    assert row["code_hash"] != plain
    assert plain not in row["code_hash"]

    u1 = await services.identity.get_or_create("discord", "dc_u1", "U1")
    u2 = await services.identity.get_or_create("discord", "dc_u2", "U2")

    res1 = await services.redeem.redeem(u1, plain)
    assert res1.ok is True

    # Reusing returns unified invalid message
    res2 = await services.redeem.redeem(u2, plain)
    assert res2.ok is False
    assert res2.message == strings.REDEEM_INVALID

    u1_after = await services.identity.get_by_id(u1.id)
    u2_after = await services.identity.get_by_id(u2.id)
    assert u1_after is not None and u1_after.points_balance == 100
    assert u2_after is not None and u2_after.points_balance == 0


async def test_redeem_concurrent_only_one_wins(services):
    [plain] = await services.admin.gen_codes(actor="dc:888001", sku="monthly", count=1)
    users = [
        await services.identity.get_or_create("discord", f"dc_race_{i}", f"R{i}")
        for i in range(6)
    ]

    results = await asyncio.gather(*(services.redeem.redeem(u, plain) for u in users))
    wins = [r for r in results if r.ok]
    losses = [r for r in results if not r.ok]
    assert len(wins) == 1
    assert len(losses) == 5
    assert all(l.message == strings.REDEEM_INVALID for l in losses)


async def test_redeem_rate_limit(make_services):
    svc = await make_services(REDEEM_MAX_ATTEMPTS=3, RATE_LIMIT_WINDOW_SECONDS=600)
    u = await svc.identity.get_or_create("discord", "dc_rl", "RL")

    for _ in range(3):
        r = await svc.redeem.redeem(u, "AA-BAD1-BAD2-BAD3")
        assert r.ok is False and r.message == strings.REDEEM_INVALID

    r4 = await svc.redeem.redeem(u, "AA-BAD1-BAD2-BAD3")
    assert r4.ok is False and r4.message == strings.REDEEM_RATE_LIMITED
