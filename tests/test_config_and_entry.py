"""Tests for .env.example completeness, bot construction without tokens, and main entrypoint."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from aiohttp import ClientSession

from app.bots.discord_bot import build_client
from app.bots.telegram_bot import build_dispatcher
from app.config import ENV_KEYS, ROOT
from app.main import ensure_runtime_secrets, run_app
from app.web import create_web_app, start_web_site
from tests.conftest import make_test_settings


def test_env_example_has_no_node_env_and_lists_all_keys():
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "NODE_ENV" not in env_example

    declared: set[str] = set()
    for line in env_example.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key = s.split("=", 1)[0].strip()
        declared.add(key)

    missing = set(ENV_KEYS) - declared
    assert not missing, f"Missing keys in .env.example: {missing}"


def test_ensure_runtime_secrets_fills_missing(tmp_path: Path):
    settings = make_test_settings(tmp_path)
    blank = settings.__class__(
        **{
            **settings.__dict__,
            "invoice_hmac_secret": "",
            "code_pepper": "",
        }
    )
    filled = ensure_runtime_secrets(blank)
    assert filled.invoice_hmac_secret
    assert filled.code_pepper
    assert filled.invoice_hmac_secret != blank.invoice_hmac_secret


async def test_bots_construct_without_tokens(services):
    dp = build_dispatcher(services)
    assert dp is not None

    client = build_client(services)
    assert client is not None
    assert client.tree.get_command("ask") is not None
    assert client.tree.get_command("redeem") is not None


async def test_http_keeps_alive_without_bot_tokens(tmp_path: Path):
    """Missing Bot Token must NOT exit the process when HTTP is enabled."""
    settings = make_test_settings(tmp_path)
    # Use an ephemeral port
    settings = settings.__class__(**{**settings.__dict__, "port": 0, "auto_migrate": True})

    # Port 0 isn't accepted by aiohttp TCPSite the same way on all platforms;
    # pick a high free port via binding probe.
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    settings = settings.__class__(**{**settings.__dict__, "port": port})

    task = asyncio.create_task(run_app(settings, only="web"))
    # Give the server a moment to start
    for _ in range(50):
        await asyncio.sleep(0.05)
        try:
            async with ClientSession() as session:
                async with session.get(f"http://127.0.0.1:{port}/health") as resp:
                    assert resp.status == 200
                    data = await resp.json()
                    assert data["ok"] is True
                    break
        except Exception:
            continue
    else:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        pytest.fail("HTTP /health did not become ready")

    # Landing page should render
    async with ClientSession() as session:
        async with session.get(f"http://127.0.0.1:{port}/") as resp:
            assert resp.status == 200
            body = await resp.text()
            assert "AI 访问权机器人" in body
            assert "Deploy on Railway" in body

    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def test_no_web_without_tokens_still_exits_2(tmp_path: Path):
    settings = make_test_settings(tmp_path)
    code = await run_app(settings, no_web=True)
    assert code == 2
