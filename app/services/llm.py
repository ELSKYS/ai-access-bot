"""Pluggable OpenAI-compatible LLM service with strict tier-based model selection."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.domain.entitlement import Tier
from app.timeutil import now_ts

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """Raised when the LLM call fails and fallback is disabled or unavailable."""


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    tier_used: Tier
    fallback_used: bool
    prompt_tokens: int
    completion_tokens: int
    cost_usd_micros: int


class ChatProvider(Protocol):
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
        """Return (reply_text, prompt_tokens, completion_tokens)."""
        ...


class OpenAICompatProvider:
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
        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        try:
            async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
                resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise LLMError(f"LLM HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            completion_tokens = int(usage.get("completion_tokens") or 0)
            return str(content), prompt_tokens, completion_tokens
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(f"LLM request failed: {exc}") from exc


class LLMService:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        provider: ChatProvider | None = None,
        clock: Callable[[], int] = now_ts,
    ):
        self.engine = engine
        self.settings = settings
        self.provider: ChatProvider = provider or OpenAICompatProvider()
        self.clock = clock

    def _tier_cfg(self, tier: Tier) -> tuple[str, str, str, int, int, float, float]:
        if tier == Tier.PAID:
            return (
                self.settings.llm_paid_base_url,
                self.settings.llm_paid_api_key,
                self.settings.llm_paid_model,
                self.settings.llm_paid_timeout_seconds,
                self.settings.llm_paid_max_output_tokens,
                self.settings.llm_paid_input_usd_per_mtok,
                self.settings.llm_paid_output_usd_per_mtok,
            )
        return (
            self.settings.llm_free_base_url,
            self.settings.llm_free_api_key,
            self.settings.llm_free_model,
            self.settings.llm_free_timeout_seconds,
            self.settings.llm_free_max_output_tokens,
            self.settings.llm_free_input_usd_per_mtok,
            self.settings.llm_free_output_usd_per_mtok,
        )

    def is_configured(self, tier: Tier) -> bool:
        _, api_key, model, *_ = self._tier_cfg(tier)
        return bool(api_key and model)

    async def complete(
        self,
        *,
        user_id: int,
        tier: Tier,
        messages: list[dict[str, str]],
    ) -> LLMResult:
        """Select model strictly by tier (never from client input) and call provider."""
        if tier == Tier.PAID:
            try:
                return await self._call_single_tier(user_id=user_id, tier=Tier.PAID, messages=messages, fallback_used=False)
            except LLMError as exc:
                if self.settings.llm_paid_failure_policy == "fallback_notice" and self.is_configured(Tier.FREE):
                    logger.warning("Paid LLM failed for user=%s (%s); falling back to FREE tier", user_id, exc)
                    return await self._call_single_tier(
                        user_id=user_id,
                        tier=Tier.FREE,
                        messages=messages,
                        fallback_used=True,
                    )
                raise
        return await self._call_single_tier(user_id=user_id, tier=Tier.FREE, messages=messages, fallback_used=False)

    async def _call_single_tier(
        self,
        *,
        user_id: int,
        tier: Tier,
        messages: list[dict[str, str]],
        fallback_used: bool,
    ) -> LLMResult:
        base_url, api_key, model, timeout_s, max_tokens, in_price, out_price = self._tier_cfg(tier)
        if not api_key or not model:
            await self._log_call(
                user_id=user_id,
                tier=tier.value,
                model=model or "unconfigured",
                prompt_tokens=0,
                completion_tokens=0,
                cost_usd_micros=0,
                latency_ms=0,
                status="unconfigured",
                error="missing api_key or model",
            )
            raise LLMError(f"Tier {tier.value} is not configured")

        t0 = time.monotonic()
        try:
            reply_text, p_tok, c_tok = await self.provider.chat(
                base_url=base_url,
                api_key=api_key,
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                timeout_seconds=timeout_s,
            )
            latency_ms = int((time.monotonic() - t0) * 1000)
            cost_micros = int(round(p_tok * in_price + c_tok * out_price))
            await self._log_call(
                user_id=user_id,
                tier=tier.value,
                model=model,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                cost_usd_micros=cost_micros,
                latency_ms=latency_ms,
                status="ok",
                error=None,
            )
            logger.info(
                "llm_call user_id=%s tier=%s model=%s prompt_tokens=%s completion_tokens=%s cost_usd=%.6f latency_ms=%s fallback=%s",
                user_id,
                tier.value,
                model,
                p_tok,
                c_tok,
                cost_micros / 1_000_000,
                latency_ms,
                fallback_used,
            )
            return LLMResult(
                text=reply_text,
                model=model,
                tier_used=tier,
                fallback_used=fallback_used,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                cost_usd_micros=cost_micros,
            )
        except Exception as exc:
            latency_ms = int((time.monotonic() - t0) * 1000)
            await self._log_call(
                user_id=user_id,
                tier=tier.value,
                model=model,
                prompt_tokens=0,
                completion_tokens=0,
                cost_usd_micros=0,
                latency_ms=latency_ms,
                status="error",
                error=str(exc)[:500],
            )
            if isinstance(exc, LLMError):
                raise
            raise LLMError(str(exc)) from exc

    async def _log_call(
        self,
        *,
        user_id: int,
        tier: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        cost_usd_micros: int,
        latency_ms: int,
        status: str,
        error: str | None,
    ) -> None:
        now = self.clock()
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO llm_calls (
                        user_id, tier, model, prompt_tokens, completion_tokens,
                        cost_usd_micros, latency_ms, status, error, created_at
                    ) VALUES (
                        :uid, :tier, :model, :pt, :ct, :cost, :lat, :status, :err, :now
                    )
                    """
                ),
                {
                    "uid": user_id,
                    "tier": tier,
                    "model": model,
                    "pt": prompt_tokens,
                    "ct": completion_tokens,
                    "cost": cost_usd_micros,
                    "lat": latency_ms,
                    "status": status,
                    "err": error,
                    "now": now,
                },
            )
