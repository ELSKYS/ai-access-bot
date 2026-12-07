"""Tests for LLM tier selection, cost logging, failure policy, and post-success point deduction."""

from __future__ import annotations

from sqlalchemy import text

from app import strings


async def test_model_tiering_and_points_deducted_only_on_success(make_services, provider):
    svc = await make_services(LLM_PAID_FAILURE_POLICY="error")
    u = await svc.identity.get_or_create("telegram", "chat_u1", "Chat1")

    # 1) Trial -> uses FREE model
    out_trial = await svc.chat.handle(
        platform="telegram",
        platform_user_id="chat_u1",
        display_name="Chat1",
        user_text="hi",
    )
    assert out_trial.ok is True
    assert provider.calls[-1].model == "deepseek-chat"

    # 2) Grant points -> uses PAID model; fail first -> NO points deducted
    await svc.admin.adjust_points(actor="tg:999001", user_id=u.user_id, delta=10)
    provider.fail_models.add("anthropic/claude-sonnet-4.5")
    out_fail = await svc.chat.handle(
        platform="telegram",
        platform_user_id="chat_u1",
        display_name="Chat1",
        user_text="fail test",
    )
    assert out_fail.ok is False
    assert out_fail.reply == strings.CHAT_ERROR
    u_mid = await svc.identity.get_by_id(u.id)
    assert u_mid is not None and u_mid.points_balance == 10

    # 3) Succeed on paid model -> deducts 1 point and logs ledger + llm_calls
    provider.fail_models.clear()
    out_ok = await svc.chat.handle(
        platform="telegram",
        platform_user_id="chat_u1",
        display_name="Chat1",
        user_text="paid test",
    )
    assert out_ok.ok is True
    assert provider.calls[-1].model == "anthropic/claude-sonnet-4.5"
    u_after = await svc.identity.get_by_id(u.id)
    assert u_after is not None and u_after.points_balance == 9

    async with svc.engine.connect() as conn:
        ledger_cnt = (
            await conn.execute(
                text("SELECT COUNT(*) FROM points_ledger WHERE user_id = :u AND reason = 'chat'"),
                {"u": u.user_id},
            )
        ).scalar_one()
        llm_cnt = (
            await conn.execute(
                text("SELECT COUNT(*) FROM llm_calls WHERE user_id = :u"),
                {"u": u.user_id},
            )
        ).scalar_one()
    assert ledger_cnt == 1
    assert llm_cnt == 3


async def test_paid_failure_fallback_notice_does_not_deduct_points(make_services, provider):
    svc = await make_services(LLM_PAID_FAILURE_POLICY="fallback_notice")
    u = await svc.identity.get_or_create("telegram", "chat_fb", "FB")
    await svc.admin.adjust_points(actor="tg:999001", user_id=u.user_id, delta=5)

    provider.fail_models.add("anthropic/claude-sonnet-4.5")
    out = await svc.chat.handle(
        platform="telegram",
        platform_user_id="chat_fb",
        display_name="FB",
        user_text="fallback?",
    )
    assert out.ok is True
    assert out.fallback_used is True
    assert out.reply.startswith(strings.CHAT_PAID_FALLBACK_NOTICE)
    assert provider.calls[-1].model == "deepseek-chat"

    u_after = await svc.identity.get_by_id(u.id)
    assert u_after is not None and u_after.points_balance == 5


async def test_subscription_user_does_not_spend_points_and_banned_never_calls_llm(services, provider):
    u = await services.identity.get_or_create("telegram", "chat_sub", "Sub")
    await services.admin.adjust_points(actor="tg:999001", user_id=u.user_id, delta=10)
    await services.admin.set_subscription(actor="tg:999001", user_id=u.user_id, days=30)

    out = await services.chat.handle(
        platform="telegram",
        platform_user_id="chat_sub",
        display_name="Sub",
        user_text="sub chat",
    )
    assert out.ok is True
    assert provider.calls[-1].model == "anthropic/claude-sonnet-4.5"
    u_after = await services.identity.get_by_id(u.id)
    assert u_after is not None and u_after.points_balance == 10

    calls_before = len(provider.calls)
    await services.admin.ban(actor="tg:999001", target=f"tg:chat_sub", banned=True)
    banned_out = await services.chat.handle(
        platform="telegram",
        platform_user_id="chat_sub",
        display_name="Sub",
        user_text="blocked?",
    )
    assert banned_out.ok is False
    assert banned_out.reply == strings.BANNED_DENY
    assert len(provider.calls) == calls_before
