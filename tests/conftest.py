"""Shared pytest fixtures: FakeClock, FakeProvider, temp SQLite DB with Alembic migration."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings, load_settings
from app.db.engine import create_db_engine
from app.db.migrate import upgrade
from app.services.container import Services, build_services
from app.services.llm import LLMError


class FakeClock:
    def __init__(self, initial: int = 1_796_700_000):  # 2026-12-08T03:20:00Z
        self.ts = initial

    def __call__(self) -> int:
        return self.ts

    def advance(self, seconds: int) -> int:
        self.ts += seconds
        return self.ts


@dataclass
class RecordedCall:
    base_url: str
    api_key: str
    model: str
    messages: list[dict[str, str]]
    max_tokens: int
    timeout_seconds: int


class FakeProvider:
    def __init__(self) -> None:
        self.calls: list[RecordedCall] = []
        self.fail_models: set[str] = set()
        self.reply_text: str = "测试回复"
        self.prompt_tokens: int = 50
        self.completion_tokens: int = 25

    async def chat(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        timeout_seconds: int,
    ) -> tuple[str, int, int]:
        self.calls.append(
            RecordedCall(
                base_url=base_url,
                api_key=api_key,
                model=model,
                messages=[dict(m) for m in messages],
                max_tokens=max_tokens,
                timeout_seconds=timeout_seconds,
            )
        )
        if model in self.fail_models:
            raise LLMError(f"Simulated failure for {model}")
        return (self.reply_text, self.prompt_tokens, self.completion_tokens)


def make_test_settings(tmp_path: Path, **overrides: Any) -> Settings:
    db_file = tmp_path / "test.db"
    env: dict[str, str] = {
        "APP_ENV": "test",
        "DATABASE_URL": f"sqlite+aiosqlite:///{db_file}",
        "TIMEZONE": "Asia/Shanghai",
        "INVOICE_HMAC_SECRET": "test_invoice_secret_32_bytes_long!!",
        "CODE_PEPPER": "test_code_pepper_32_bytes_long!!",
        "LLM_FREE_API_KEY": "sk-free-test",
        "LLM_FREE_MODEL": "deepseek-chat",
        "LLM_PAID_API_KEY": "sk-paid-test",
        "LLM_PAID_MODEL": "anthropic/claude-sonnet-4.5",
        "LLM_PAID_FAILURE_POLICY": "fallback_notice",
        "TRIAL_DAYS": "7",
        "DAILY_LIMIT_TRIAL": "40",
        "DAILY_LIMIT_PAID": "120",
        "POINTS_PER_REPLY": "1",
        "SUBSCRIPTION_DAYS": "30",
        "POINTS_PACK_SIZE": "100",
        "STARS_PRICE_MONTHLY": "300",
        "STARS_PRICE_POINTS": "150",
        "INVOICE_TTL_MINUTES": "30",
        "BIND_CODE_TTL_MINUTES": "10",
        "BIND_TARGET_POINTS_TOLERANCE": "5",
        "RATE_LIMIT_WINDOW_SECONDS": "600",
        "REDEEM_MAX_ATTEMPTS": "5",
        "BIND_MAX_ATTEMPTS": "5",
        "BIND_MAX_CREATES": "3",
        "TELEGRAM_ADMIN_IDS": "999001",
        "DISCORD_ADMIN_IDS": "888001",
    }
    for k, v in overrides.items():
        env[k] = str(v)
    return load_settings(env)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
async def make_services(tmp_path: Path, clock: FakeClock, provider: FakeProvider):
    created: list[Services] = []

    async def _factory(**overrides: Any) -> Services:
        settings = make_test_settings(tmp_path, **overrides)
        engine = create_db_engine(settings)
        await upgrade(engine)
        svc = build_services(settings, engine=engine, provider=provider, clock=clock)
        svc.owns_engine = True
        created.append(svc)
        return svc

    yield _factory

    for svc in created:
        await svc.close()


@pytest.fixture
async def services(make_services) -> Services:
    return await make_services()
