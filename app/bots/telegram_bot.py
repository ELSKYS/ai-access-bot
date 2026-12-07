"""Telegram bot adapter built with aiogram 3 (handles only messaging, no direct DB writes)."""

from __future__ import annotations

import logging

from aiogram import Dispatcher, F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

from app import strings
from app.bots.common import command_arg, format_memory_snapshot, is_admin, split_message
from app.services.container import Services

logger = logging.getLogger(__name__)


def _pay_keyboard(services: Services) -> InlineKeyboardMarkup:
    s = services.settings
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=strings.PAY_BTN_MONTHLY.format(
                        days=s.subscription_days, price=s.stars_price_monthly
                    ),
                    callback_data="buy:monthly",
                )
            ],
            [
                InlineKeyboardButton(
                    text=strings.PAY_BTN_POINTS.format(
                        size=s.points_pack_size, price=s.stars_price_points
                    ),
                    callback_data="buy:points",
                )
            ],
        ]
    )


def build_dispatcher(services: Services) -> Dispatcher:
    dp = Dispatcher()
    router = Router(name="ai_access_telegram")
    router.message.filter(F.chat.type == "private")

    async def _send_long(message: Message, text: str) -> None:
        for chunk in split_message(text, 4096):
            await message.answer(chunk)

    @router.message(CommandStart())
    async def cmd_start(message: Message) -> None:
        assert message.from_user is not None
        await services.identity.get_or_create(
            "telegram", str(message.from_user.id), message.from_user.full_name
        )
        await message.answer(
            strings.WELCOME.format(
                trial_days=services.settings.trial_days,
                daily_limit=services.settings.daily_limit_trial,
            )
        )

    @router.message(Command("help"))
    async def cmd_help(message: Message) -> None:
        await message.answer(strings.HELP)

    @router.message(Command("terms"))
    async def cmd_terms(message: Message) -> None:
        await message.answer(strings.TERMS)

    @router.message(Command("paysupport"))
    async def cmd_paysupport(message: Message) -> None:
        await message.answer(
            strings.PAYSUPPORT.format(contact=services.settings.support_contact)
        )

    @router.message(Command("status"))
    async def cmd_status(message: Message) -> None:
        assert message.from_user is not None
        text = await services.status.format_status(
            platform="telegram",
            platform_user_id=str(message.from_user.id),
            display_name=message.from_user.full_name,
        )
        await _send_long(message, text)

    @router.message(Command("pay"))
    async def cmd_pay(message: Message) -> None:
        assert message.from_user is not None
        await services.identity.get_or_create(
            "telegram", str(message.from_user.id), message.from_user.full_name
        )
        s = services.settings
        await message.answer(
            strings.PAY_TELEGRAM.format(
                days=s.subscription_days,
                monthly_price=s.stars_price_monthly,
                paid_limit=s.daily_limit_paid,
                points_size=s.points_pack_size,
                points_price=s.stars_price_points,
                per_reply=s.points_per_reply,
            ),
            reply_markup=_pay_keyboard(services),
        )

    @router.callback_query(F.data.startswith("buy:"))
    async def cb_buy(callback: CallbackQuery) -> None:
        assert callback.from_user is not None
        sku = (callback.data or "").split(":", 1)[1]
        if sku not in ("monthly", "points"):
            await callback.answer("未知商品", show_alert=True)
            return
        rec = await services.identity.get_or_create(
            "telegram", str(callback.from_user.id), callback.from_user.full_name
        )
        if rec.is_banned or rec.user_is_banned:
            await callback.answer(strings.BANNED_DENY, show_alert=True)
            return

        inv = services.payments.create_invoice(user_id=rec.user_id, sku=sku)
        if callback.message is not None:
            await callback.message.answer_invoice(
                title=inv.title,
                description=inv.description,
                payload=inv.payload,
                currency=inv.currency,
                prices=[LabeledPrice(label=inv.title, amount=inv.amount)],
                provider_token="",
            )
        await callback.answer()

    @router.pre_checkout_query()
    async def handle_pre_checkout(query: PreCheckoutQuery) -> None:
        try:
            verdict = await services.payments.validate_pre_checkout(
                platform_user_id=str(query.from_user.id),
                payload=query.invoice_payload,
                currency=query.currency,
                total_amount=query.total_amount,
            )
            if verdict.ok:
                await query.answer(ok=True)
            else:
                await query.answer(
                    ok=False,
                    error_message=verdict.error_message or strings.PRECHECKOUT_BAD_PAYLOAD,
                )
        except Exception:
            logger.exception("Error during pre_checkout_query")
            await query.answer(ok=False, error_message=strings.PRECHECKOUT_BAD_PAYLOAD)

    @router.message(F.successful_payment)
    async def handle_successful_payment(message: Message) -> None:
        assert message.from_user is not None and message.successful_payment is not None
        sp = message.successful_payment
        res = await services.payments.fulfill(
            platform_user_id=str(message.from_user.id),
            charge_id=sp.telegram_payment_charge_id,
            provider_charge_id=sp.provider_payment_charge_id,
            payload=sp.invoice_payload,
            currency=sp.currency,
            total_amount=sp.total_amount,
        )
        await message.answer(res.message)

    @router.message(Command("redeem"))
    async def cmd_redeem(message: Message) -> None:
        assert message.from_user is not None
        code = command_arg(message.text or "")
        rec = await services.identity.get_or_create(
            "telegram", str(message.from_user.id), message.from_user.full_name
        )
        res = await services.redeem.redeem(rec, code)
        await message.answer(res.message)

    @router.message(Command("bind"))
    async def cmd_bind(message: Message) -> None:
        assert message.from_user is not None
        rec = await services.identity.get_or_create(
            "telegram", str(message.from_user.id), message.from_user.full_name
        )
        res = await services.binding.create(rec)
        await message.answer(res.message)

    @router.message(Command("bindcode"))
    async def cmd_bindcode(message: Message) -> None:
        assert message.from_user is not None
        code = command_arg(message.text or "")
        rec = await services.identity.get_or_create(
            "telegram", str(message.from_user.id), message.from_user.full_name
        )
        res = await services.binding.redeem(rec, code)
        await message.answer(res.message)

    @router.message(Command("memory"))
    async def cmd_memory(message: Message) -> None:
        assert message.from_user is not None
        rec = await services.identity.get_or_create(
            "telegram", str(message.from_user.id), message.from_user.full_name
        )
        snap = await services.memory.show(rec.user_id)
        await _send_long(message, format_memory_snapshot(snap))

    @router.message(Command("remember"))
    async def cmd_remember(message: Message) -> None:
        assert message.from_user is not None
        arg = command_arg(message.text or "")
        if not arg:
            await message.answer(strings.MEMORY_USAGE_HINT)
            return
        rec = await services.identity.get_or_create(
            "telegram", str(message.from_user.id), message.from_user.full_name
        )
        saved = await services.memory.remember(rec.user_id, arg)
        await message.answer(strings.MEMORY_SAVED.format(text=saved))

    @router.message(Command("forget"))
    async def cmd_forget(message: Message) -> None:
        assert message.from_user is not None
        rec = await services.identity.get_or_create(
            "telegram", str(message.from_user.id), message.from_user.full_name
        )
        await services.memory.clear(rec.user_id)
        await message.answer(strings.MEMORY_CLEARED)

    # === Admin commands ===
    def _admin_actor(message: Message) -> str | None:
        assert message.from_user is not None
        uid = str(message.from_user.id)
        if not is_admin("telegram", uid, services.settings):
            return None
        return f"tg:{uid}"

    @router.message(Command("admin"))
    async def cmd_admin_help(message: Message) -> None:
        if not _admin_actor(message):
            await message.answer(strings.ADMIN_ONLY)
            return
        await message.answer(strings.ADMIN_HELP)

    @router.message(Command("admin_user"))
    async def cmd_admin_user(message: Message) -> None:
        actor = _admin_actor(message)
        if not actor:
            await message.answer(strings.ADMIN_ONLY)
            return
        arg = command_arg(message.text or "")
        if not arg:
            await message.answer("用法：/admin_user <user_id|tg:id|dc:id>")
            return
        try:
            out = await services.admin.get_user(actor=actor, target=arg)
            await _send_long(message, out)
        except ValueError as exc:
            await message.answer(str(exc))

    @router.message(Command("admin_quota"))
    async def cmd_admin_quota(message: Message) -> None:
        actor = _admin_actor(message)
        if not actor:
            await message.answer(strings.ADMIN_ONLY)
            return
        parts = command_arg(message.text or "").split()
        if len(parts) != 2:
            await message.answer("用法：/admin_quota <user_id> <limit|reset>")
            return
        try:
            uid = int(parts[0])
            lim = None if parts[1].lower() == "reset" else int(parts[1])
            await message.answer(await services.admin.set_daily_limit(actor=actor, user_id=uid, limit=lim))
        except ValueError as exc:
            await message.answer(f"参数错误：{exc}")

    @router.message(Command("admin_points"))
    async def cmd_admin_points(message: Message) -> None:
        actor = _admin_actor(message)
        if not actor:
            await message.answer(strings.ADMIN_ONLY)
            return
        parts = command_arg(message.text or "").split()
        if len(parts) != 2:
            await message.answer("用法：/admin_points <user_id> <delta>")
            return
        try:
            uid, delta = int(parts[0]), int(parts[1])
            await message.answer(await services.admin.adjust_points(actor=actor, user_id=uid, delta=delta))
        except ValueError as exc:
            await message.answer(f"参数错误：{exc}")

    @router.message(Command("admin_sub"))
    async def cmd_admin_sub(message: Message) -> None:
        actor = _admin_actor(message)
        if not actor:
            await message.answer(strings.ADMIN_ONLY)
            return
        parts = command_arg(message.text or "").split()
        if len(parts) != 2:
            await message.answer("用法：/admin_sub <user_id> <days|0>")
            return
        try:
            uid, days = int(parts[0]), int(parts[1])
            await message.answer(await services.admin.set_subscription(actor=actor, user_id=uid, days=days))
        except ValueError as exc:
            await message.answer(f"参数错误：{exc}")

    @router.message(Command("admin_ban"))
    async def cmd_admin_ban(message: Message) -> None:
        actor = _admin_actor(message)
        if not actor:
            await message.answer(strings.ADMIN_ONLY)
            return
        parts = command_arg(message.text or "").split()
        if len(parts) != 2 or parts[1].lower() not in ("on", "off"):
            await message.answer("用法：/admin_ban <user_id|tg:id|dc:id> <on|off>")
            return
        try:
            await message.answer(
                await services.admin.ban(actor=actor, target=parts[0], banned=parts[1].lower() == "on")
            )
        except ValueError as exc:
            await message.answer(str(exc))

    @router.message(Command("admin_orders"))
    async def cmd_admin_orders(message: Message) -> None:
        actor = _admin_actor(message)
        if not actor:
            await message.answer(strings.ADMIN_ONLY)
            return
        arg = command_arg(message.text or "")
        try:
            uid = int(arg)
            await _send_long(message, await services.admin.list_orders(actor=actor, user_id=uid))
        except ValueError:
            await message.answer("用法：/admin_orders <user_id>")

    @router.message(Command("admin_refund"))
    async def cmd_admin_refund(message: Message) -> None:
        actor = _admin_actor(message)
        if not actor:
            await message.answer(strings.ADMIN_ONLY)
            return
        parts = command_arg(message.text or "").split()
        if not parts:
            await message.answer("用法：/admin_refund <charge_id> [api]")
            return
        charge_id = parts[0]
        call_api = len(parts) > 1 and parts[1].lower() == "api"
        res = await services.admin.refund(actor=actor, charge_id=charge_id)
        reply = res.message
        if res.ok and call_api and res.telegram_user_id and message.bot is not None:
            try:
                await message.bot.refund_star_payment(
                    user_id=int(res.telegram_user_id),
                    telegram_payment_charge_id=charge_id,
                )
                reply += "\n已调用 Telegram refundStarPayment 接口退回 Stars。"
            except Exception as exc:
                reply += f"\n调用 Telegram refundStarPayment 失败：{exc}"
        await message.answer(reply)

    @router.message(Command("admin_gencode"))
    async def cmd_admin_gencode(message: Message) -> None:
        actor = _admin_actor(message)
        if not actor:
            await message.answer(strings.ADMIN_ONLY)
            return
        parts = command_arg(message.text or "").split()
        if not parts or parts[0] not in ("monthly", "points"):
            await message.answer("用法：/admin_gencode <monthly|points> [count]")
            return
        try:
            count = int(parts[1]) if len(parts) > 1 else 1
            codes = await services.admin.gen_codes(actor=actor, sku=parts[0], count=count)
            await _send_long(
                message,
                "已生成卡密（明文仅展示这一次，请妥善保存）：\n" + "\n".join(codes),
            )
        except ValueError as exc:
            await message.answer(f"参数错误：{exc}")

    @router.message(Command("admin_clearmem"))
    async def cmd_admin_clearmem(message: Message) -> None:
        actor = _admin_actor(message)
        if not actor:
            await message.answer(strings.ADMIN_ONLY)
            return
        arg = command_arg(message.text or "")
        try:
            uid = int(arg)
            await message.answer(await services.admin.clear_memory(actor=actor, user_id=uid))
        except ValueError:
            await message.answer("用法：/admin_clearmem <user_id>")

    @router.message(F.text & ~F.text.startswith("/"))
    async def handle_chat(message: Message) -> None:
        assert message.from_user is not None and message.text is not None
        if message.bot is not None:
            await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        outcome = await services.chat.handle(
            platform="telegram",
            platform_user_id=str(message.from_user.id),
            display_name=message.from_user.full_name,
            user_text=message.text,
        )
        await _send_long(message, outcome.reply)

    dp.include_router(router)
    return dp
