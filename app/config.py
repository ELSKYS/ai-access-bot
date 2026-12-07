"""Central configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

ROOT = Path(__file__).resolve().parents[1]

# Keep in sync with .env.example (tested by test_config_and_entry.py)
ENV_KEYS: tuple[str, ...] = (
    "APP_ENV",
    "LOG_LEVEL",
    "PORT",
    "PUBLIC_REPO_URL",
    "RAILWAY_TEMPLATE_URL",
    "DATABASE_URL",
    "AUTO_MIGRATE",
    "TIMEZONE",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_ADMIN_IDS",
    "DISCORD_BOT_TOKEN",
    "DISCORD_ADMIN_IDS",
    "DISCORD_GUILD_IDS",
    "INVOICE_HMAC_SECRET",
    "CODE_PEPPER",
    "TRIAL_DAYS",
    "DAILY_LIMIT_TRIAL",
    "DAILY_LIMIT_PAID",
    "POINTS_PER_REPLY",
    "SUBSCRIPTION_DAYS",
    "POINTS_PACK_SIZE",
    "STARS_PRICE_MONTHLY",
    "STARS_PRICE_POINTS",
    "INVOICE_TTL_MINUTES",
    "LLM_FREE_BASE_URL",
    "LLM_FREE_API_KEY",
    "LLM_FREE_MODEL",
    "LLM_FREE_TIMEOUT_SECONDS",
    "LLM_FREE_MAX_OUTPUT_TOKENS",
    "LLM_FREE_INPUT_USD_PER_MTOK",
    "LLM_FREE_OUTPUT_USD_PER_MTOK",
    "LLM_PAID_BASE_URL",
    "LLM_PAID_API_KEY",
    "LLM_PAID_MODEL",
    "LLM_PAID_TIMEOUT_SECONDS",
    "LLM_PAID_MAX_OUTPUT_TOKENS",
    "LLM_PAID_INPUT_USD_PER_MTOK",
    "LLM_PAID_OUTPUT_USD_PER_MTOK",
    "LLM_PAID_FAILURE_POLICY",
    "MEMORY_PROFILE_TOKEN_BUDGET",
    "MEMORY_SUMMARY_TOKEN_BUDGET",
    "MEMORY_RECENT_TOKEN_BUDGET",
    "MEMORY_MAX_RECENT_MESSAGES",
    "BIND_CODE_TTL_MINUTES",
    "BIND_TARGET_POINTS_TOLERANCE",
    "RATE_LIMIT_WINDOW_SECONDS",
    "REDEEM_MAX_ATTEMPTS",
    "BIND_MAX_ATTEMPTS",
    "BIND_MAX_CREATES",
    "REDEEM_CODE_PREFIX",
    "SUPPORT_CONTACT",
)


def _get(env: Mapping[str, str], key: str, default: str = "") -> str:
    val = env.get(key)
    return default if val is None else val.strip()


def _csv_ids(env: Mapping[str, str], key: str) -> frozenset[str]:
    raw = _get(env, key, "")
    if not raw:
        return frozenset()
    return frozenset(item.strip() for item in raw.split(",") if item.strip())


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = _get(env, key, "")
    if raw == "":
        return default
    return int(raw)


def _float(env: Mapping[str, str], key: str, default: float) -> float:
    raw = _get(env, key, "")
    if raw == "":
        return default
    return float(raw)


def _bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = _get(env, key, "").lower()
    if raw == "":
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"Invalid boolean value for {key}: {raw!r}")


def normalize_database_url(raw_url: str, root: Path = ROOT) -> str:
    """Normalize SQLite / Postgres URLs for SQLAlchemy async drivers."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://") :]
    if url.startswith("postgresql+asyncpg://") or url.startswith("sqlite+aiosqlite://"):
        if url.startswith("sqlite+aiosqlite:///"):
            path_part = url[len("sqlite+aiosqlite:///") :]
            return _resolve_sqlite_url(path_part, root)
        return url
    if url.startswith("sqlite:///"):
        path_part = url[len("sqlite:///") :]
        return _resolve_sqlite_url(path_part, root)
    if url.startswith("sqlite:"):
        path_part = url[len("sqlite:") :]
        return _resolve_sqlite_url(path_part, root)
    return url


def _resolve_sqlite_url(path_part: str, root: Path) -> str:
    if path_part == ":memory:":
        return "sqlite+aiosqlite:///:memory:"
    p = Path(path_part)
    if not p.is_absolute():
        p = (root / p).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+aiosqlite:///{p}"


@dataclass(frozen=True)
class Settings:
    app_env: str
    log_level: str
    port: int
    public_repo_url: str
    railway_template_url: str
    database_url: str
    auto_migrate: bool
    timezone: str

    telegram_bot_token: str
    telegram_admin_ids: frozenset[str]

    discord_bot_token: str
    discord_admin_ids: frozenset[str]
    discord_guild_ids: frozenset[str]

    invoice_hmac_secret: str
    code_pepper: str

    trial_days: int
    daily_limit_trial: int
    daily_limit_paid: int
    points_per_reply: int
    subscription_days: int
    points_pack_size: int
    stars_price_monthly: int
    stars_price_points: int
    invoice_ttl_minutes: int

    llm_free_base_url: str
    llm_free_api_key: str
    llm_free_model: str
    llm_free_timeout_seconds: int
    llm_free_max_output_tokens: int
    llm_free_input_usd_per_mtok: float
    llm_free_output_usd_per_mtok: float

    llm_paid_base_url: str
    llm_paid_api_key: str
    llm_paid_model: str
    llm_paid_timeout_seconds: int
    llm_paid_max_output_tokens: int
    llm_paid_input_usd_per_mtok: float
    llm_paid_output_usd_per_mtok: float
    llm_paid_failure_policy: str

    memory_profile_token_budget: int
    memory_summary_token_budget: int
    memory_recent_token_budget: int
    memory_max_recent_messages: int

    bind_code_ttl_minutes: int
    bind_target_points_tolerance: int
    rate_limit_window_seconds: int
    redeem_max_attempts: int
    bind_max_attempts: int
    bind_max_creates: int
    redeem_code_prefix: str
    support_contact: str

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def validate_for_runtime(self) -> None:
        errors: list[str] = []
        # INVOICE_HMAC_SECRET / CODE_PEPPER 可在启动时自动生成，不再强制退出
        if self.llm_paid_failure_policy not in ("fallback_notice", "error"):
            errors.append("LLM_PAID_FAILURE_POLICY 只能是 fallback_notice 或 error")
        if self.trial_days <= 0 or self.daily_limit_trial < 0 or self.daily_limit_paid < 0:
            errors.append("TRIAL_DAYS / DAILY_LIMIT_* 配置值不合法")
        if self.points_per_reply <= 0:
            errors.append("POINTS_PER_REPLY 必须大于 0")
        if errors:
            raise ValueError("配置校验失败：\n- " + "\n- ".join(errors))


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    src = os.environ if env is None else env
    raw_db = _get(src, "DATABASE_URL", "sqlite+aiosqlite:///./data/ai_access.db")
    policy = _get(src, "LLM_PAID_FAILURE_POLICY", "fallback_notice")
    if policy not in ("fallback_notice", "error"):
        raise ValueError(f"LLM_PAID_FAILURE_POLICY must be 'fallback_notice' or 'error', got {policy!r}")

    return Settings(
        app_env=_get(src, "APP_ENV", "development"),
        log_level=_get(src, "LOG_LEVEL", "INFO").upper(),
        port=_int(src, "PORT", 8080),
        public_repo_url=_get(src, "PUBLIC_REPO_URL", "https://github.com/ELSKYS/ai-access-bot"),
        railway_template_url=_get(src, "RAILWAY_TEMPLATE_URL", "https://railway.com/new/template?template=https://github.com/ELSKYS/ai-access-bot"),
        database_url=normalize_database_url(raw_db),
        auto_migrate=_bool(src, "AUTO_MIGRATE", False),
        timezone=_get(src, "TIMEZONE", "Asia/Shanghai"),
        telegram_bot_token=_get(src, "TELEGRAM_BOT_TOKEN", ""),
        telegram_admin_ids=_csv_ids(src, "TELEGRAM_ADMIN_IDS"),
        discord_bot_token=_get(src, "DISCORD_BOT_TOKEN", ""),
        discord_admin_ids=_csv_ids(src, "DISCORD_ADMIN_IDS"),
        discord_guild_ids=_csv_ids(src, "DISCORD_GUILD_IDS"),
        invoice_hmac_secret=_get(src, "INVOICE_HMAC_SECRET", ""),
        code_pepper=_get(src, "CODE_PEPPER", ""),
        trial_days=_int(src, "TRIAL_DAYS", 7),
        daily_limit_trial=_int(src, "DAILY_LIMIT_TRIAL", 40),
        daily_limit_paid=_int(src, "DAILY_LIMIT_PAID", 120),
        points_per_reply=_int(src, "POINTS_PER_REPLY", 1),
        subscription_days=_int(src, "SUBSCRIPTION_DAYS", 30),
        points_pack_size=_int(src, "POINTS_PACK_SIZE", 100),
        stars_price_monthly=_int(src, "STARS_PRICE_MONTHLY", 300),
        stars_price_points=_int(src, "STARS_PRICE_POINTS", 150),
        invoice_ttl_minutes=_int(src, "INVOICE_TTL_MINUTES", 30),
        llm_free_base_url=_get(src, "LLM_FREE_BASE_URL", "https://api.deepseek.com/v1").rstrip("/"),
        llm_free_api_key=_get(src, "LLM_FREE_API_KEY", ""),
        llm_free_model=_get(src, "LLM_FREE_MODEL", "deepseek-chat"),
        llm_free_timeout_seconds=_int(src, "LLM_FREE_TIMEOUT_SECONDS", 30),
        llm_free_max_output_tokens=_int(src, "LLM_FREE_MAX_OUTPUT_TOKENS", 800),
        llm_free_input_usd_per_mtok=_float(src, "LLM_FREE_INPUT_USD_PER_MTOK", 0.27),
        llm_free_output_usd_per_mtok=_float(src, "LLM_FREE_OUTPUT_USD_PER_MTOK", 1.10),
        llm_paid_base_url=_get(src, "LLM_PAID_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
        llm_paid_api_key=_get(src, "LLM_PAID_API_KEY", ""),
        llm_paid_model=_get(src, "LLM_PAID_MODEL", "anthropic/claude-sonnet-4.5"),
        llm_paid_timeout_seconds=_int(src, "LLM_PAID_TIMEOUT_SECONDS", 60),
        llm_paid_max_output_tokens=_int(src, "LLM_PAID_MAX_OUTPUT_TOKENS", 1500),
        llm_paid_input_usd_per_mtok=_float(src, "LLM_PAID_INPUT_USD_PER_MTOK", 3.0),
        llm_paid_output_usd_per_mtok=_float(src, "LLM_PAID_OUTPUT_USD_PER_MTOK", 15.0),
        llm_paid_failure_policy=policy,
        memory_profile_token_budget=_int(src, "MEMORY_PROFILE_TOKEN_BUDGET", 300),
        memory_summary_token_budget=_int(src, "MEMORY_SUMMARY_TOKEN_BUDGET", 600),
        memory_recent_token_budget=_int(src, "MEMORY_RECENT_TOKEN_BUDGET", 1500),
        memory_max_recent_messages=_int(src, "MEMORY_MAX_RECENT_MESSAGES", 20),
        bind_code_ttl_minutes=_int(src, "BIND_CODE_TTL_MINUTES", 10),
        bind_target_points_tolerance=_int(src, "BIND_TARGET_POINTS_TOLERANCE", 5),
        rate_limit_window_seconds=_int(src, "RATE_LIMIT_WINDOW_SECONDS", 600),
        redeem_max_attempts=_int(src, "REDEEM_MAX_ATTEMPTS", 5),
        bind_max_attempts=_int(src, "BIND_MAX_ATTEMPTS", 5),
        bind_max_creates=_int(src, "BIND_MAX_CREATES", 3),
        redeem_code_prefix=_get(src, "REDEEM_CODE_PREFIX", "AA") or "AA",
        support_contact=_get(src, "SUPPORT_CONTACT", "请发送 /paysupport 获取管理员联系方式"),
    )
