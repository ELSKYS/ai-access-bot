"""Application entrypoint: HTTP landing page + optional Telegram/Discord bots."""

from __future__ import annotations

import argparse
import asyncio
import logging
import secrets
import sys
from dataclasses import replace
from typing import Sequence

from aiogram import Bot
from dotenv import load_dotenv

from app.bots.discord_bot import build_client
from app.bots.telegram_bot import build_dispatcher
from app.config import ROOT, Settings, load_settings
from app.db.migrate import upgrade
from app.domain.entitlement import Tier
from app.services.container import build_services
from app.web import start_web_site

logger = logging.getLogger("ai_access_bot")


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run AI Access Telegram/Discord bots + HTTP")
    parser.add_argument(
        "--only",
        choices=("telegram", "discord", "web"),
        default=None,
        help="Run only one component (web = HTTP only)",
    )
    parser.add_argument(
        "--no-web",
        action="store_true",
        help="Do not start the HTTP landing page (local bot-only mode)",
    )
    return parser.parse_args(argv)


def ensure_runtime_secrets(settings: Settings) -> Settings:
    """Auto-generate HMAC/pepper secrets when missing so the process stays alive on Railway."""
    invoice = settings.invoice_hmac_secret
    pepper = settings.code_pepper
    changed = False
    if not invoice:
        invoice = secrets.token_urlsafe(32)
        logger.warning("未配置 INVOICE_HMAC_SECRET，已在进程内自动生成（重启后会变化，生产请写入服务变量）。")
        changed = True
    if not pepper:
        pepper = secrets.token_urlsafe(32)
        logger.warning("未配置 CODE_PEPPER，已在进程内自动生成（重启后会变化，生产请写入服务变量）。")
        changed = True
    if not changed:
        return settings
    return replace(settings, invoice_hmac_secret=invoice, code_pepper=pepper)


async def run_app(settings: Settings, *, only: str | None = None, no_web: bool = False) -> int:
    try:
        settings.validate_for_runtime()
    except ValueError as exc:
        logger.error("%s", exc)
        return 2

    settings = ensure_runtime_secrets(settings)

    run_web = only in (None, "web") and not no_web
    run_tg = only in (None, "telegram")
    run_dc = only in (None, "discord")
    if only == "web":
        run_tg = False
        run_dc = False

    has_tg = bool(settings.telegram_bot_token) and run_tg
    has_dc = bool(settings.discord_bot_token) and run_dc

    bots_status = {
        "telegram": "运行中" if has_tg else ("已跳过（未配置 Token）" if run_tg else "未启动"),
        "discord": "运行中" if has_dc else ("已跳过（未配置 Token）" if run_dc else "未启动"),
    }

    if run_tg and not settings.telegram_bot_token:
        logger.warning("未配置 TELEGRAM_BOT_TOKEN，跳过 Telegram 端；HTTP 落地页仍会保持运行。")
    if run_dc and not settings.discord_bot_token:
        logger.warning("未配置 DISCORD_BOT_TOKEN，跳过 Discord 端；HTTP 落地页仍会保持运行。")

    if not has_tg and not has_dc and not run_web:
        logger.error("未检测到可用的 Bot Token，且未启用 HTTP。请配置 Token 或去掉 --no-web。")
        return 2

    services = build_services(settings)
    if not services.llm.is_configured(Tier.FREE):
        logger.warning("未配置 LLM_FREE_API_KEY，免费/体验对话将提示未配置。")
    if not services.llm.is_configured(Tier.PAID):
        logger.warning("未配置 LLM_PAID_API_KEY，付费对话将按 LLM_PAID_FAILURE_POLICY 处理。")

    web_runner = None
    try:
        if settings.auto_migrate:
            await upgrade(services.engine)

        tasks: list[asyncio.Task[None]] = []
        tg_bot: Bot | None = None
        dc_client = None

        if run_web:
            web_runner = await start_web_site(settings, bots_status)
            logger.info("HTTP 已监听 0.0.0.0:%s （/ 与 /health）", settings.port)

        if has_tg:
            tg_bot = Bot(token=settings.telegram_bot_token)
            dp = build_dispatcher(services)
            tasks.append(
                asyncio.create_task(
                    dp.start_polling(tg_bot, handle_signals=False),
                    name="telegram_polling",
                )
            )

        if has_dc:
            dc_client = build_client(services)
            tasks.append(
                asyncio.create_task(
                    dc_client.start(settings.discord_bot_token),
                    name="discord_client",
                )
            )

        if not tasks:
            # HTTP-only keep-alive: sleep forever until cancelled
            stop = asyncio.Event()
            try:
                await stop.wait()
            except asyncio.CancelledError:
                raise
            return 0

        try:
            await asyncio.gather(*tasks)
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if tg_bot is not None:
                await tg_bot.session.close()
            if dc_client is not None and not dc_client.is_closed():
                await dc_client.close()
    finally:
        if web_runner is not None:
            await web_runner.cleanup()
        await services.close()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv(ROOT / ".env")
    args = _parse_args(argv)
    settings = load_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    try:
        return asyncio.run(run_app(settings, only=args.only, no_web=args.no_web))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
