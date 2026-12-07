"""Discord bot adapter built with discord.py (handles only messaging, no direct DB writes)."""

from __future__ import annotations

import logging
from typing import Literal

import discord
from discord import app_commands

from app import strings
from app.bots.common import format_memory_snapshot, is_admin, split_message
from app.services.container import Services

logger = logging.getLogger(__name__)


class AccessDiscordClient(discord.Client):
    def __init__(self, services: Services, intents: discord.Intents):
        super().__init__(intents=intents)
        self.services = services
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        guild_ids = self.services.settings.discord_guild_ids
        if guild_ids:
            for gid in guild_ids:
                try:
                    guild = discord.Object(id=int(gid))
                    self.tree.copy_global_to(guild=guild)
                    await self.tree.sync(guild=guild)
                except Exception:
                    logger.exception("Failed syncing Discord commands to guild=%s", gid)
        else:
            await self.tree.sync()

    async def on_ready(self) -> None:
        logger.info("Discord bot logged in as %s", self.user)

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        if not isinstance(message.channel, discord.DMChannel):
            return
        content = (message.content or "").strip()
        if not content:
            return
        async with message.channel.typing():
            outcome = await self.services.chat.handle(
                platform="discord",
                platform_user_id=str(message.author.id),
                display_name=message.author.display_name,
                user_text=content,
            )
        for chunk in split_message(outcome.reply, 2000):
            await message.channel.send(chunk)


async def _send_interaction_long(
    interaction: discord.Interaction,
    text: str,
    *,
    ephemeral: bool = False,
) -> None:
    chunks = split_message(text, 2000)
    await interaction.followup.send(chunks[0], ephemeral=ephemeral)
    for extra in chunks[1:]:
        await interaction.followup.send(extra, ephemeral=ephemeral)


def build_client(services: Services) -> AccessDiscordClient:
    intents = discord.Intents.default()
    intents.dm_messages = True
    client = AccessDiscordClient(services=services, intents=intents)
    tree = client.tree

    @tree.command(name="help", description="查看 AI 访问权助手可用命令")
    async def slash_help(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(strings.HELP, ephemeral=True)

    @tree.command(name="terms", description="查看服务条款")
    async def slash_terms(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(strings.TERMS, ephemeral=True)

    @tree.command(name="paysupport", description="查看支付与售后支持")
    async def slash_paysupport(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            strings.PAYSUPPORT.format(contact=services.settings.support_contact),
            ephemeral=True,
        )

    @tree.command(name="pay", description="了解卡密兑换与跨平台同步方式")
    async def slash_pay(interaction: discord.Interaction) -> None:
        await services.identity.get_or_create(
            "discord", str(interaction.user.id), interaction.user.display_name
        )
        await interaction.response.send_message(strings.PAY_DISCORD, ephemeral=True)

    @tree.command(name="status", description="查看当前权益、到期时间、点数与今日额度")
    async def slash_status(interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True, ephemeral=True)
        text = await services.status.format_status(
            platform="discord",
            platform_user_id=str(interaction.user.id),
            display_name=interaction.user.display_name,
        )
        await _send_interaction_long(interaction, text, ephemeral=True)

    @tree.command(name="ask", description="向 AI 助手提问")
    @app_commands.describe(prompt="你想咨询的问题")
    async def slash_ask(interaction: discord.Interaction, prompt: str) -> None:
        await interaction.response.defer(thinking=True)
        outcome = await services.chat.handle(
            platform="discord",
            platform_user_id=str(interaction.user.id),
            display_name=interaction.user.display_name,
            user_text=prompt,
        )
        await _send_interaction_long(interaction, outcome.reply)

    @tree.command(name="redeem", description="兑换卡密")
    @app_commands.describe(code="管理员发放的卡密")
    async def slash_redeem(interaction: discord.Interaction, code: str) -> None:
        await interaction.response.defer(thinking=True, ephemeral=True)
        rec = await services.identity.get_or_create(
            "discord", str(interaction.user.id), interaction.user.display_name
        )
        res = await services.redeem.redeem(rec, code)
        await interaction.followup.send(res.message, ephemeral=True)

    @tree.command(name="bind", description="生成跨平台绑定码（需已有月卡或点数）")
    async def slash_bind(interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True, ephemeral=True)
        rec = await services.identity.get_or_create(
            "discord", str(interaction.user.id), interaction.user.display_name
        )
        res = await services.binding.create(rec)
        await interaction.followup.send(res.message, ephemeral=True)

    @tree.command(name="bindcode", description="使用跨平台绑定码同步另一端权益")
    @app_commands.describe(code="另一平台生成的绑定码")
    async def slash_bindcode(interaction: discord.Interaction, code: str) -> None:
        await interaction.response.defer(thinking=True, ephemeral=True)
        rec = await services.identity.get_or_create(
            "discord", str(interaction.user.id), interaction.user.display_name
        )
        res = await services.binding.redeem(rec, code)
        await interaction.followup.send(res.message, ephemeral=True)

    @tree.command(name="memory", description="查看当前记住的偏好与摘要")
    async def slash_memory(interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True, ephemeral=True)
        rec = await services.identity.get_or_create(
            "discord", str(interaction.user.id), interaction.user.display_name
        )
        snap = await services.memory.show(rec.user_id)
        await _send_interaction_long(interaction, format_memory_snapshot(snap), ephemeral=True)

    @tree.command(name="remember", description="记住一条偏好或长期要求")
    @app_commands.describe(content="希望助手记住的内容")
    async def slash_remember(interaction: discord.Interaction, content: str) -> None:
        await interaction.response.defer(thinking=True, ephemeral=True)
        rec = await services.identity.get_or_create(
            "discord", str(interaction.user.id), interaction.user.display_name
        )
        saved = await services.memory.remember(rec.user_id, content)
        await interaction.followup.send(strings.MEMORY_SAVED.format(text=saved), ephemeral=True)

    @tree.command(name="forget", description="清空你的全部对话记忆")
    async def slash_forget(interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True, ephemeral=True)
        rec = await services.identity.get_or_create(
            "discord", str(interaction.user.id), interaction.user.display_name
        )
        await services.memory.clear(rec.user_id)
        await interaction.followup.send(strings.MEMORY_CLEARED, ephemeral=True)

    # === Admin slash commands ===
    def _admin_actor(interaction: discord.Interaction) -> str | None:
        uid = str(interaction.user.id)
        if not is_admin("discord", uid, services.settings):
            return None
        return f"dc:{uid}"

    @tree.command(name="admin_user", description="[管理员] 查询用户详情")
    async def slash_admin_user(interaction: discord.Interaction, target: str) -> None:
        actor = _admin_actor(interaction)
        if not actor:
            await interaction.response.send_message(strings.ADMIN_ONLY, ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        try:
            out = await services.admin.get_user(actor=actor, target=target)
            await _send_interaction_long(interaction, out, ephemeral=True)
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)

    @tree.command(name="admin_quota", description="[管理员] 调整或重置用户每日额度")
    async def slash_admin_quota(
        interaction: discord.Interaction, user_id: int, limit: str
    ) -> None:
        actor = _admin_actor(interaction)
        if not actor:
            await interaction.response.send_message(strings.ADMIN_ONLY, ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        try:
            lim = None if limit.strip().lower() == "reset" else int(limit)
            out = await services.admin.set_daily_limit(actor=actor, user_id=user_id, limit=lim)
            await interaction.followup.send(out, ephemeral=True)
        except ValueError as exc:
            await interaction.followup.send(f"参数错误：{exc}", ephemeral=True)

    @tree.command(name="admin_points", description="[管理员] 增减用户点数")
    async def slash_admin_points(
        interaction: discord.Interaction, user_id: int, delta: int
    ) -> None:
        actor = _admin_actor(interaction)
        if not actor:
            await interaction.response.send_message(strings.ADMIN_ONLY, ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        try:
            out = await services.admin.adjust_points(actor=actor, user_id=user_id, delta=delta)
            await interaction.followup.send(out, ephemeral=True)
        except ValueError as exc:
            await interaction.followup.send(f"参数错误：{exc}", ephemeral=True)

    @tree.command(name="admin_sub", description="[管理员] 开通/续期或关闭月卡")
    async def slash_admin_sub(
        interaction: discord.Interaction, user_id: int, days: int
    ) -> None:
        actor = _admin_actor(interaction)
        if not actor:
            await interaction.response.send_message(strings.ADMIN_ONLY, ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        try:
            out = await services.admin.set_subscription(actor=actor, user_id=user_id, days=days)
            await interaction.followup.send(out, ephemeral=True)
        except ValueError as exc:
            await interaction.followup.send(f"参数错误：{exc}", ephemeral=True)

    @tree.command(name="admin_ban", description="[管理员] 封禁或解封用户/身份")
    async def slash_admin_ban(
        interaction: discord.Interaction, target: str, state: Literal["on", "off"]
    ) -> None:
        actor = _admin_actor(interaction)
        if not actor:
            await interaction.response.send_message(strings.ADMIN_ONLY, ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        try:
            out = await services.admin.ban(actor=actor, target=target, banned=(state == "on"))
            await interaction.followup.send(out, ephemeral=True)
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)

    @tree.command(name="admin_orders", description="[管理员] 查看用户订单")
    async def slash_admin_orders(interaction: discord.Interaction, user_id: int) -> None:
        actor = _admin_actor(interaction)
        if not actor:
            await interaction.response.send_message(strings.ADMIN_ONLY, ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        out = await services.admin.list_orders(actor=actor, user_id=user_id)
        await _send_interaction_long(interaction, out, ephemeral=True)

    @tree.command(name="admin_refund", description="[管理员] 标记退款并回退权益")
    async def slash_admin_refund(interaction: discord.Interaction, charge_id: str) -> None:
        actor = _admin_actor(interaction)
        if not actor:
            await interaction.response.send_message(strings.ADMIN_ONLY, ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        res = await services.admin.refund(actor=actor, charge_id=charge_id)
        await interaction.followup.send(res.message, ephemeral=True)

    @tree.command(name="admin_gencode", description="[管理员] 生成卡密（仅管理员可见一次）")
    async def slash_admin_gencode(
        interaction: discord.Interaction,
        sku: Literal["monthly", "points"],
        count: int = 1,
    ) -> None:
        actor = _admin_actor(interaction)
        if not actor:
            await interaction.response.send_message(strings.ADMIN_ONLY, ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        try:
            codes = await services.admin.gen_codes(actor=actor, sku=sku, count=count)
            await _send_interaction_long(
                interaction,
                "已生成卡密（明文仅展示这一次，请妥善保存）：\n" + "\n".join(codes),
                ephemeral=True,
            )
        except ValueError as exc:
            await interaction.followup.send(f"参数错误：{exc}", ephemeral=True)

    @tree.command(name="admin_clearmem", description="[管理员] 清空用户记忆")
    async def slash_admin_clearmem(interaction: discord.Interaction, user_id: int) -> None:
        actor = _admin_actor(interaction)
        if not actor:
            await interaction.response.send_message(strings.ADMIN_ONLY, ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        out = await services.admin.clear_memory(actor=actor, user_id=user_id)
        await interaction.followup.send(out, ephemeral=True)

    return client
