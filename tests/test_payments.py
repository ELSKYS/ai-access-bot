"""Tests for Telegram Stars HMAC payloads, pre-checkout, idempotent fulfillment, renewal, and refund."""

from __future__ import annotations

from sqlalchemy import text

from app.security import sign_invoice_payload, verify_invoice_payload


async def test_invoice_payload_sign_verify_tamper_and_length(services, clock):
    payload = sign_invoice_payload(
        services.settings.invoice_hmac_secret,
        user_id=123456789,
        sku="monthly",
        expires_at=clock.ts + 1800,
    )
    assert len(payload.encode("utf-8")) <= 128

    parsed = verify_invoice_payload(
        services.settings.invoice_hmac_secret, payload, now=clock.ts, check_expiry=True
    )
    assert parsed is not None
    assert parsed.user_id == 123456789
    assert parsed.sku == "monthly"

    # Tamper payload
    tampered = payload.replace("123456789", "999999999")
    assert verify_invoice_payload(services.settings.invoice_hmac_secret, tampered) is None

    # Expired check
    assert (
        verify_invoice_payload(
            services.settings.invoice_hmac_secret,
            payload,
            now=clock.ts + 1900,
            check_expiry=True,
        )
        is None
    )


async def test_pre_checkout_validation_and_no_fulfill(services, clock):
    rec = await services.identity.get_or_create("telegram", "tg_pay_1", "Payer")
    inv = services.payments.create_invoice(user_id=rec.user_id, sku="points")
    assert inv.currency == "XTR"

    ok = await services.payments.validate_pre_checkout(
        platform_user_id="tg_pay_1",
        payload=inv.payload,
        currency="XTR",
        total_amount=inv.amount,
    )
    assert ok.ok is True

    # Ensure pre-checkout did NOT grant points
    refreshed = await services.identity.get_by_id(rec.id)
    assert refreshed is not None and refreshed.points_balance == 0

    # Wrong amount / currency rejected
    bad_amt = await services.payments.validate_pre_checkout(
        platform_user_id="tg_pay_1",
        payload=inv.payload,
        currency="XTR",
        total_amount=inv.amount - 1,
    )
    assert bad_amt.ok is False

    bad_cur = await services.payments.validate_pre_checkout(
        platform_user_id="tg_pay_1",
        payload=inv.payload,
        currency="USD",
        total_amount=inv.amount,
    )
    assert bad_cur.ok is False

    # Banned user rejected
    await services.admin.ban(actor="tg:999001", target=str(rec.user_id), banned=True)
    banned_verdict = await services.payments.validate_pre_checkout(
        platform_user_id="tg_pay_1",
        payload=inv.payload,
        currency="XTR",
        total_amount=inv.amount,
    )
    assert banned_verdict.ok is False


async def test_stars_fulfill_idempotency_and_monthly_renewal(services, clock):
    rec = await services.identity.get_or_create("telegram", "tg_stars_1", "StarUser")

    # 1) Points purchase + duplicate notification
    pts_inv = services.payments.create_invoice(user_id=rec.user_id, sku="points")
    res1 = await services.payments.fulfill(
        platform_user_id="tg_stars_1",
        charge_id="tg_charge_001",
        provider_charge_id="prov_001",
        payload=pts_inv.payload,
        currency="XTR",
        total_amount=pts_inv.amount,
    )
    assert res1.status == "fulfilled"
    assert res1.grant is not None and res1.grant.points_balance == 100

    res_dup = await services.payments.fulfill(
        platform_user_id="tg_stars_1",
        charge_id="tg_charge_001",
        provider_charge_id="prov_001",
        payload=pts_inv.payload,
        currency="XTR",
        total_amount=pts_inv.amount,
    )
    assert res_dup.status == "duplicate"

    # Balance stayed 100
    after_dup = await services.identity.get_by_id(rec.id)
    assert after_dup is not None and after_dup.points_balance == 100

    # 2) Monthly renewal: max(now, subscription_until) + 30d
    m_inv1 = services.payments.create_invoice(user_id=rec.user_id, sku="monthly")
    m1 = await services.payments.fulfill(
        platform_user_id="tg_stars_1",
        charge_id="tg_charge_002",
        provider_charge_id=None,
        payload=m_inv1.payload,
        currency="XTR",
        total_amount=m_inv1.amount,
    )
    assert m1.status == "fulfilled"
    expected_until_1 = clock.ts + 30 * 86400
    assert m1.grant is not None and m1.grant.subscription_until == expected_until_1

    # Advance 10 days and renew while still active -> extends from existing subscription_until
    clock.advance(10 * 86400)
    m_inv2 = services.payments.create_invoice(user_id=rec.user_id, sku="monthly")
    m2 = await services.payments.fulfill(
        platform_user_id="tg_stars_1",
        charge_id="tg_charge_003",
        provider_charge_id=None,
        payload=m_inv2.payload,
        currency="XTR",
        total_amount=m_inv2.amount,
    )
    assert m2.grant is not None and m2.grant.subscription_until == expected_until_1 + 30 * 86400

    # 3) Refund marks status='refunded' and reverts points
    refund_res = await services.admin.refund(actor="tg:999001", charge_id="tg_charge_001")
    assert refund_res.ok is True
    async with services.engine.connect() as conn:
        status_val = (
            await conn.execute(
                text("SELECT status FROM orders WHERE telegram_payment_charge_id = 'tg_charge_001'")
            )
        ).scalar_one()
    assert status_val == "refunded"
    after_refund = await services.identity.get_by_id(rec.id)
    assert after_refund is not None and after_refund.points_balance == 0
