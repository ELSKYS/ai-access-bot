"""Telegram Stars (XTR) payments, SKU fulfillment, and refund handling."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app import strings
from app.config import Settings
from app.db.engine import for_update
from app.security import sign_invoice_payload, verify_invoice_payload
from app.services.audit import write_audit_in_tx
from app.services.identity import IdentityService
from app.timeutil import fmt_local, now_ts


@dataclass(frozen=True)
class InvoiceSpec:
    sku: str
    title: str
    description: str
    payload: str
    currency: str
    amount: int


@dataclass(frozen=True)
class GrantResult:
    sku: str
    subscription_until: int | None
    points_added: int
    points_balance: int


@dataclass(frozen=True)
class PreCheckoutVerdict:
    ok: bool
    error_message: str | None = None


@dataclass(frozen=True)
class FulfillResult:
    status: str  # "fulfilled" | "duplicate" | "needs_review"
    message: str
    grant: GrantResult | None = None


@dataclass(frozen=True)
class RefundResult:
    ok: bool
    message: str
    telegram_user_id: str | None = None


async def grant_sku_in_tx(
    conn: AsyncConnection,
    *,
    engine: AsyncEngine,
    user_id: int,
    sku: str,
    now: int,
    settings: Settings,
    reason: str,
    ref: str,
) -> GrantResult:
    """Grant monthly subscription or points pack atomically within an existing transaction."""
    lock_clause = for_update(engine)
    row = (
        await conn.execute(
            text(
                f"SELECT subscription_until, points_balance FROM users WHERE id = :uid{lock_clause}"
            ),
            {"uid": user_id},
        )
    ).mappings().first()
    if row is None:
        raise ValueError(f"Unknown user_id={user_id}")

    sub_until = int(row["subscription_until"]) if row["subscription_until"] is not None else None
    points_balance = int(row["points_balance"])

    if sku == "monthly":
        base = max(now, sub_until or 0)
        new_until = base + settings.subscription_days * 86400
        await conn.execute(
            text("UPDATE users SET subscription_until = :until WHERE id = :uid"),
            {"until": new_until, "uid": user_id},
        )
        return GrantResult(
            sku="monthly",
            subscription_until=new_until,
            points_added=0,
            points_balance=points_balance,
        )

    if sku == "points":
        pts = settings.points_pack_size
        new_bal = (
            await conn.execute(
                text(
                    """
                    UPDATE users
                    SET points_balance = points_balance + :pts
                    WHERE id = :uid
                    RETURNING points_balance
                    """
                ),
                {"pts": pts, "uid": user_id},
            )
        ).scalar_one()
        await conn.execute(
            text(
                """
                INSERT INTO points_ledger (user_id, delta, reason, ref, created_at)
                VALUES (:uid, :delta, :reason, :ref, :now)
                """
            ),
            {"uid": user_id, "delta": pts, "reason": reason, "ref": ref, "now": now},
        )
        return GrantResult(
            sku="points",
            subscription_until=sub_until,
            points_added=pts,
            points_balance=int(new_bal),
        )

    raise ValueError(f"Unsupported SKU: {sku}")


class PaymentService:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        identity: IdentityService,
        clock: Callable[[], int] = now_ts,
    ):
        self.engine = engine
        self.settings = settings
        self.identity = identity
        self.clock = clock

    def sku_price(self, sku: str) -> int:
        if sku == "monthly":
            return self.settings.stars_price_monthly
        if sku == "points":
            return self.settings.stars_price_points
        raise ValueError(f"Unknown SKU: {sku}")

    def create_invoice(self, *, user_id: int, sku: str) -> InvoiceSpec:
        now = self.clock()
        exp = now + self.settings.invoice_ttl_minutes * 60
        payload = sign_invoice_payload(
            self.settings.invoice_hmac_secret,
            user_id=user_id,
            sku=sku,
            expires_at=exp,
        )
        if sku == "monthly":
            return InvoiceSpec(
                sku="monthly",
                title=strings.INVOICE_MONTHLY_TITLE.format(days=self.settings.subscription_days),
                description=strings.INVOICE_MONTHLY_DESC.format(
                    paid_limit=self.settings.daily_limit_paid
                ),
                payload=payload,
                currency="XTR",
                amount=self.settings.stars_price_monthly,
            )
        if sku == "points":
            return InvoiceSpec(
                sku="points",
                title=strings.INVOICE_POINTS_TITLE.format(size=self.settings.points_pack_size),
                description=strings.INVOICE_POINTS_DESC.format(
                    size=self.settings.points_pack_size,
                    per_reply=self.settings.points_per_reply,
                ),
                payload=payload,
                currency="XTR",
                amount=self.settings.stars_price_points,
            )
        raise ValueError(f"Unknown SKU: {sku}")

    async def validate_pre_checkout(
        self,
        *,
        platform_user_id: str,
        payload: str,
        currency: str,
        total_amount: int,
    ) -> PreCheckoutVerdict:
        """Read-only pre-checkout check (never grants entitlements)."""
        now = self.clock()
        parsed = verify_invoice_payload(
            self.settings.invoice_hmac_secret,
            payload,
            now=now,
            check_expiry=True,
        )
        if parsed is None:
            return PreCheckoutVerdict(ok=False, error_message=strings.PRECHECKOUT_BAD_PAYLOAD)

        rec = await self.identity.get_by_platform("telegram", str(platform_user_id))
        if rec is None:
            return PreCheckoutVerdict(ok=False, error_message=strings.PRECHECKOUT_USER_MISMATCH)
        if rec.is_banned or rec.user_is_banned:
            return PreCheckoutVerdict(ok=False, error_message=strings.PRECHECKOUT_BANNED)
        if rec.user_id != parsed.user_id:
            return PreCheckoutVerdict(ok=False, error_message=strings.PRECHECKOUT_USER_MISMATCH)

        expected_amount = self.sku_price(parsed.sku)
        if currency != "XTR" or total_amount != expected_amount:
            return PreCheckoutVerdict(ok=False, error_message=strings.PRECHECKOUT_BAD_AMOUNT)

        return PreCheckoutVerdict(ok=True)

    async def fulfill(
        self,
        *,
        platform_user_id: str,
        charge_id: str,
        provider_charge_id: str | None,
        payload: str,
        currency: str,
        total_amount: int,
    ) -> FulfillResult:
        """Idempotently record order and grant entitlement in a single transaction."""
        now = self.clock()
        rec = await self.identity.get_or_create("telegram", str(platform_user_id))

        # Verify signature without rejecting expired TTL (user already paid)
        parsed = verify_invoice_payload(
            self.settings.invoice_hmac_secret,
            payload,
            now=now,
            check_expiry=False,
        )
        valid_payment = (
            parsed is not None
            and currency == "XTR"
            and total_amount == self.sku_price(parsed.sku)
        )
        target_user_id = parsed.user_id if parsed is not None else rec.user_id
        sku = parsed.sku if parsed is not None else "unknown"
        order_status = "paid" if valid_payment else "needs_review"

        async with self.engine.begin() as conn:
            inserted_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO orders (
                            user_id, identity_id, provider, sku, amount, currency, status,
                            telegram_payment_charge_id, provider_payment_charge_id,
                            invoice_payload, created_at
                        ) VALUES (
                            :uid, :iid, 'telegram_stars', :sku, :amount, :currency, :status,
                            :tg_cid, :prov_cid, :payload, :now
                        )
                        ON CONFLICT (telegram_payment_charge_id) DO NOTHING
                        RETURNING id
                        """
                    ),
                    {
                        "uid": target_user_id,
                        "iid": rec.id,
                        "sku": sku,
                        "amount": total_amount,
                        "currency": currency,
                        "status": order_status,
                        "tg_cid": charge_id,
                        "prov_cid": provider_charge_id,
                        "payload": payload,
                        "now": now,
                    },
                )
            ).scalar_one_or_none()

            if inserted_id is None:
                return FulfillResult(status="duplicate", message=strings.PAY_DUPLICATE)

            if not valid_payment:
                await write_audit_in_tx(
                    conn,
                    actor="system",
                    action="payment_needs_review",
                    target=f"order:{inserted_id}",
                    detail={
                        "charge_id": charge_id,
                        "user_id": target_user_id,
                        "currency": currency,
                        "amount": total_amount,
                    },
                    now=now,
                )
                return FulfillResult(status="needs_review", message=strings.PAY_NEEDS_REVIEW)

            grant = await grant_sku_in_tx(
                conn,
                engine=self.engine,
                user_id=target_user_id,
                sku=sku,
                now=now,
                settings=self.settings,
                reason="stars_purchase",
                ref=charge_id,
            )

        if grant.sku == "monthly":
            msg = strings.PAY_OK_MONTHLY.format(
                until=fmt_local(grant.subscription_until, self.settings.timezone)
            )
        else:
            msg = strings.PAY_OK_POINTS.format(
                points=grant.points_added,
                balance=grant.points_balance,
            )
        return FulfillResult(status="fulfilled", message=msg, grant=grant)

    async def mark_refund(self, *, charge_id: str, actor: str) -> RefundResult:
        now = self.clock()
        lock_clause = for_update(self.engine)
        async with self.engine.begin() as conn:
            order = (
                await conn.execute(
                    text(
                        f"""
                        SELECT o.id, o.user_id, o.identity_id, o.sku, o.status, i.platform_user_id
                        FROM orders o
                        LEFT JOIN identities i ON i.id = o.identity_id
                        WHERE o.telegram_payment_charge_id = :cid{lock_clause}
                        """
                    ),
                    {"cid": charge_id},
                )
            ).mappings().first()
            if order is None:
                return RefundResult(ok=False, message=f"未找到订单：{charge_id}")
            if order["status"] == "refunded":
                return RefundResult(
                    ok=True,
                    message=f"订单 {charge_id} 已是 refunded 状态。",
                    telegram_user_id=order["platform_user_id"],
                )

            user_id = int(order["user_id"])
            sku = str(order["sku"])

            user_row = (
                await conn.execute(
                    text(
                        f"SELECT subscription_until, points_balance FROM users WHERE id = :uid{lock_clause}"
                    ),
                    {"uid": user_id},
                )
            ).mappings().first()

            if user_row is not None:
                if sku == "points":
                    bal = int(user_row["points_balance"])
                    deduct = min(bal, self.settings.points_pack_size)
                    if deduct > 0:
                        await conn.execute(
                            text(
                                "UPDATE users SET points_balance = points_balance - :d WHERE id = :uid"
                            ),
                            {"d": deduct, "uid": user_id},
                        )
                        await conn.execute(
                            text(
                                """
                                INSERT INTO points_ledger (user_id, delta, reason, ref, created_at)
                                VALUES (:uid, :delta, 'refund', :ref, :now)
                                """
                            ),
                            {"uid": user_id, "delta": -deduct, "ref": charge_id, "now": now},
                        )
                elif sku == "monthly":
                    sub_until = user_row["subscription_until"]
                    if sub_until is not None:
                        reverted = int(sub_until) - self.settings.subscription_days * 86400
                        new_until = reverted if reverted > now else None
                        await conn.execute(
                            text("UPDATE users SET subscription_until = :u WHERE id = :uid"),
                            {"u": new_until, "uid": user_id},
                        )

            await conn.execute(
                text(
                    "UPDATE orders SET status = 'refunded', refunded_at = :now WHERE id = :oid"
                ),
                {"now": now, "oid": order["id"]},
            )
            await write_audit_in_tx(
                conn,
                actor=actor,
                action="refund",
                target=f"order:{order['id']}",
                detail={"charge_id": charge_id, "user_id": user_id, "sku": sku},
                now=now,
            )
            return RefundResult(
                ok=True,
                message=f"订单 {charge_id} 已标记为 refunded，并已回退对应权益。",
                telegram_user_id=order["platform_user_id"],
            )
