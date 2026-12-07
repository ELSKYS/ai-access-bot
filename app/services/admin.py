"""Admin operations (every action writes an audit_logs record)."""

from __future__ import annotations

from typing import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.services.audit import write_audit_in_tx
from app.services.memory import MemoryService
from app.services.payments import PaymentService
from app.services.redeem import RedeemService
from app.timeutil import fmt_local, now_ts, usage_date


class AdminService:
    def __init__(
        self,
        *,
        engine: AsyncEngine,
        settings: Settings,
        memory: MemoryService,
        payments: PaymentService,
        redeem: RedeemService,
        clock: Callable[[], int] = now_ts,
    ):
        self.engine = engine
        self.settings = settings
        self.memory = memory
        self.payments = payments
        self.redeem = redeem
        self.clock = clock

    async def _resolve_target(self, target: str) -> tuple[str, int]:
        """Resolve '123', 'tg:123', 'dc:456' into ('user'|'identity', id)."""
        t = target.strip()
        if t.startswith("tg:") or t.startswith("dc:"):
            prefix, pid = t.split(":", 1)
            platform = "telegram" if prefix == "tg" else "discord"
            async with self.engine.connect() as conn:
                row = (
                    await conn.execute(
                        text(
                            "SELECT id FROM identities WHERE platform = :p AND platform_user_id = :pid"
                        ),
                        {"p": platform, "pid": pid.strip()},
                    )
                ).first()
                if row is None:
                    raise ValueError(f"未找到平台身份：{target}")
                return ("identity", int(row[0]))
        try:
            uid = int(t)
        except ValueError as exc:
            raise ValueError(f"无效目标格式：{target}（请传 user_id 或 tg:<id> / dc:<id>）") from exc
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(text("SELECT id FROM users WHERE id = :uid"), {"uid": uid})
            ).first()
            if row is None:
                raise ValueError(f"未找到用户：{uid}")
            return ("user", uid)

    async def get_user(self, *, actor: str, target: str) -> str:
        kind, obj_id = await self._resolve_target(target)
        now = self.clock()
        day = usage_date(now, self.settings.timezone)

        async with self.engine.begin() as conn:
            if kind == "identity":
                uid = (
                    await conn.execute(
                        text("SELECT user_id FROM identities WHERE id = :id"),
                        {"id": obj_id},
                    )
                ).scalar_one()
            else:
                uid = obj_id

            u = (
                await conn.execute(text("SELECT * FROM users WHERE id = :uid"), {"uid": uid})
            ).mappings().first()
            idents = (
                await conn.execute(
                    text("SELECT * FROM identities WHERE user_id = :uid ORDER BY id"),
                    {"uid": uid},
                )
            ).mappings().all()
            usage_cnt = (
                await conn.execute(
                    text(
                        "SELECT count FROM daily_usage WHERE user_id = :uid AND usage_date = :d"
                    ),
                    {"uid": uid, "d": day},
                )
            ).scalar_one_or_none()
            mem_cnt = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM memory_messages WHERE user_id = :uid"),
                    {"uid": uid},
                )
            ).scalar_one()
            await write_audit_in_tx(
                conn,
                actor=actor,
                action="admin_user",
                target=f"user:{uid}",
                detail={"query": target},
                now=now,
            )

        tz = self.settings.timezone
        lines = [
            f"【用户 #{uid}】",
            f"封禁：{bool(u['is_banned'])} | 点数：{u['points_balance']} | 合并至：{u['merged_into_user_id'] or '-'}",
            f"月卡到期：{fmt_local(u['subscription_until'], tz)}",
            f"每日额度覆盖：{u['daily_limit_override'] if u['daily_limit_override'] is not None else '默认'}",
            f"今日用量（{day}）：{usage_cnt or 0} | 记忆消息数：{mem_cnt}",
            "绑定身份：",
        ]
        for ident in idents:
            lines.append(
                f"  - [{ident['platform']}:{ident['platform_user_id']}] "
                f"ban={bool(ident['is_banned'])} "
                f"trial={fmt_local(ident['trial_started_at'], tz)} ~ {fmt_local(ident['trial_ends_at'], tz)}"
            )
        return "\n".join(lines)

    async def set_daily_limit(self, *, actor: str, user_id: int, limit: int | None) -> str:
        now = self.clock()
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "UPDATE users SET daily_limit_override = :lim WHERE id = :uid RETURNING id"
                    ),
                    {"lim": limit, "uid": user_id},
                )
            ).first()
            if row is None:
                raise ValueError(f"未找到用户：{user_id}")
            await write_audit_in_tx(
                conn,
                actor=actor,
                action="admin_quota",
                target=f"user:{user_id}",
                detail={"daily_limit_override": limit},
                now=now,
            )
        return f"用户 {user_id} 每日额度已{'恢复默认' if limit is None else f'设为 {limit}'}。"

    async def adjust_points(self, *, actor: str, user_id: int, delta: int) -> str:
        now = self.clock()
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        UPDATE users
                        SET points_balance = CASE
                            WHEN points_balance + :delta < 0 THEN 0
                            ELSE points_balance + :delta
                        END
                        WHERE id = :uid
                        RETURNING points_balance
                        """
                    ),
                    {"delta": delta, "uid": user_id},
                )
            ).first()
            if row is None:
                raise ValueError(f"未找到用户：{user_id}")
            new_bal = int(row[0])
            await conn.execute(
                text(
                    """
                    INSERT INTO points_ledger (user_id, delta, reason, ref, created_at)
                    VALUES (:uid, :delta, 'admin_adjust', :actor, :now)
                    """
                ),
                {"uid": user_id, "delta": delta, "actor": actor, "now": now},
            )
            await write_audit_in_tx(
                conn,
                actor=actor,
                action="admin_points",
                target=f"user:{user_id}",
                detail={"delta": delta, "new_balance": new_bal},
                now=now,
            )
        return f"用户 {user_id} 点数已调整（{delta:+d}），当前余额：{new_bal}。"

    async def set_subscription(self, *, actor: str, user_id: int, days: int) -> str:
        now = self.clock()
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    text("SELECT subscription_until FROM users WHERE id = :uid"),
                    {"uid": user_id},
                )
            ).mappings().first()
            if row is None:
                raise ValueError(f"未找到用户：{user_id}")
            if days <= 0:
                new_until = None
            else:
                cur = int(row["subscription_until"] or 0)
                new_until = max(now, cur) + days * 86400
            await conn.execute(
                text("UPDATE users SET subscription_until = :u WHERE id = :uid"),
                {"u": new_until, "uid": user_id},
            )
            await write_audit_in_tx(
                conn,
                actor=actor,
                action="admin_sub",
                target=f"user:{user_id}",
                detail={"days": days, "subscription_until": new_until},
                now=now,
            )
        if new_until is None:
            return f"已关闭用户 {user_id} 的月卡。"
        return f"用户 {user_id} 月卡已设置至 {fmt_local(new_until, self.settings.timezone)}。"

    async def ban(self, *, actor: str, target: str, banned: bool) -> str:
        kind, obj_id = await self._resolve_target(target)
        now = self.clock()
        val = 1 if banned else 0
        async with self.engine.begin() as conn:
            if kind == "identity":
                await conn.execute(
                    text("UPDATE identities SET is_banned = :v WHERE id = :id"),
                    {"v": val, "id": obj_id},
                )
            else:
                await conn.execute(
                    text("UPDATE users SET is_banned = :v WHERE id = :id"),
                    {"v": val, "id": obj_id},
                )
            await write_audit_in_tx(
                conn,
                actor=actor,
                action="admin_ban",
                target=f"{kind}:{obj_id}",
                detail={"banned": banned, "raw_target": target},
                now=now,
            )
        return f"已{'封禁' if banned else '解封'} {kind}:{obj_id}。"

    async def list_orders(self, *, actor: str, user_id: int) -> str:
        now = self.clock()
        async with self.engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, provider, sku, amount, currency, status,
                               telegram_payment_charge_id, created_at
                        FROM orders
                        WHERE user_id = :uid
                        ORDER BY id DESC
                        LIMIT 20
                        """
                    ),
                    {"uid": user_id},
                )
            ).mappings().all()
            await write_audit_in_tx(
                conn,
                actor=actor,
                action="admin_orders",
                target=f"user:{user_id}",
                detail={"count": len(rows)},
                now=now,
            )
        if not rows:
            return f"用户 {user_id} 暂无订单。"
        lines = [f"【用户 {user_id} 最近订单】"]
        for r in rows:
            lines.append(
                f"#{r['id']} [{r['status']}] {r['sku']} {r['amount']} {r['currency']} "
                f"charge={r['telegram_payment_charge_id']} ({fmt_local(r['created_at'], self.settings.timezone)})"
            )
        return "\n".join(lines)

    async def refund(self, *, actor: str, charge_id: str):
        return await self.payments.mark_refund(charge_id=charge_id, actor=actor)

    async def gen_codes(self, *, actor: str, sku: str, count: int) -> list[str]:
        return await self.redeem.generate(sku=sku, count=count, actor=actor)

    async def clear_memory(self, *, actor: str, user_id: int) -> str:
        now = self.clock()
        await self.memory.clear(user_id)
        async with self.engine.begin() as conn:
            await write_audit_in_tx(
                conn,
                actor=actor,
                action="admin_clearmem",
                target=f"user:{user_id}",
                detail={},
                now=now,
            )
        return f"已清空用户 {user_id} 的全部记忆。"
