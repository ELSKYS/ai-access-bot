"""Shared bot presentation helpers (no DB access)."""

from __future__ import annotations

from app import strings
from app.config import Settings
from app.services.memory import MemorySnapshot


def split_message(text: str, limit: int) -> list[str]:
    if not text:
        return [""]
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        cut = remaining.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut])
        remaining = remaining[cut:].lstrip("\n")
    return chunks


def is_admin(platform: str, platform_user_id: str, settings: Settings) -> bool:
    pid = str(platform_user_id)
    if platform == "telegram":
        return pid in settings.telegram_admin_ids
    if platform == "discord":
        return pid in settings.discord_admin_ids
    return False


def command_arg(text: str) -> str:
    """Extract argument portion after '/cmd '."""
    parts = text.strip().split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def format_memory_snapshot(snap: MemorySnapshot) -> str:
    if not (snap.preferences or snap.requirements or snap.summary or snap.recent_count):
        return strings.MEMORY_EMPTY
    lines = [strings.MEMORY_HEADER]
    if snap.preferences:
        lines.append(f"偏好：\n{snap.preferences}")
    if snap.requirements:
        lines.append(f"要求：\n{snap.requirements}")
    if snap.summary:
        lines.append(f"历史摘要：\n{snap.summary}")
    lines.append(f"近期消息条数：{snap.recent_count}")
    return "\n\n".join(lines)
