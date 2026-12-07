"""Tests for admin commands and mandatory audit_logs entries."""

from __future__ import annotations

from sqlalchemy import text


async def test_admin_operations_write_audit_logs(services):
    u = await services.identity.get_or_create("telegram", "adm_u1", "AdmUser")
    await services.memory.remember(u.user_id, "测试偏好")

    info = await services.admin.get_user(actor="tg:999001", target=f"tg:adm_u1")
    assert f"用户 #{u.user_id}" in info

    await services.admin.set_daily_limit(actor="tg:999001", user_id=u.user_id, limit=88)
    await services.admin.adjust_points(actor="tg:999001", user_id=u.user_id, delta=20)
    await services.admin.set_subscription(actor="tg:999001", user_id=u.user_id, days=15)
    await services.admin.ban(actor="tg:999001", target=str(u.user_id), banned=True)
    await services.admin.list_orders(actor="tg:999001", user_id=u.user_id)
    await services.admin.clear_memory(actor="tg:999001", user_id=u.user_id)

    async with services.engine.connect() as conn:
        actions = (
            await conn.execute(text("SELECT action FROM audit_logs ORDER BY id"))
        ).scalars().all()

    assert actions == [
        "admin_user",
        "admin_quota",
        "admin_points",
        "admin_sub",
        "admin_ban",
        "admin_orders",
        "admin_clearmem",
    ]
