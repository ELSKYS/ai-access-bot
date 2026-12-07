"""Lightweight HTTP landing page and health endpoint for Railway / one-click deploy."""

from __future__ import annotations

from aiohttp import web

from app.config import Settings

LANDING_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AI 访问权机器人 · Telegram + Discord</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #0b1220;
      --card: #121a2b;
      --text: #e8eefc;
      --muted: #9db0d0;
      --accent: #7c5cff;
      --accent2: #22c55e;
      --border: rgba(255,255,255,.08);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "PingFang SC", "Noto Sans SC", sans-serif;
      background: radial-gradient(1200px 600px at 10% -10%, #1a2450 0%, transparent 50%),
                  radial-gradient(900px 500px at 100% 0%, #2a1848 0%, transparent 45%),
                  var(--bg);
      color: var(--text);
      min-height: 100vh;
      line-height: 1.6;
    }}
    .wrap {{ max-width: 880px; margin: 0 auto; padding: 48px 20px 80px; }}
    .badge {{
      display: inline-flex; gap: 8px; align-items: center;
      padding: 6px 12px; border-radius: 999px;
      background: rgba(124,92,255,.15); color: #c7b7ff;
      font-size: 13px; border: 1px solid rgba(124,92,255,.35);
    }}
    h1 {{ font-size: clamp(1.8rem, 4vw, 2.6rem); margin: 18px 0 10px; letter-spacing: -0.02em; }}
    .lead {{ color: var(--muted); font-size: 1.05rem; max-width: 62ch; }}
    .card {{
      margin-top: 28px; padding: 22px 22px 18px;
      background: color-mix(in srgb, var(--card) 92%, black);
      border: 1px solid var(--border); border-radius: 18px;
      box-shadow: 0 20px 60px rgba(0,0,0,.35);
    }}
    ul {{ margin: 12px 0 0; padding-left: 1.2rem; color: var(--muted); }}
    li {{ margin: 6px 0; }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 12px; margin-top: 28px; }}
    a.btn {{
      display: inline-flex; align-items: center; justify-content: center; gap: 8px;
      padding: 12px 18px; border-radius: 12px; text-decoration: none; font-weight: 600;
      border: 1px solid transparent;
    }}
    a.btn-primary {{ background: var(--accent); color: white; }}
    a.btn-primary[aria-disabled="true"] {{ opacity: .55; pointer-events: none; }}
    a.btn-secondary {{ background: transparent; color: var(--text); border-color: var(--border); }}
    .status {{
      margin-top: 18px; font-size: 14px; color: var(--muted);
      display: flex; gap: 10px; flex-wrap: wrap;
    }}
    .pill {{
      display: inline-flex; align-items: center; gap: 6px;
      padding: 4px 10px; border-radius: 999px; border: 1px solid var(--border);
      background: rgba(255,255,255,.03);
    }}
    .dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--accent2); }}
    code {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .92em; }}
    footer {{ margin-top: 36px; color: var(--muted); font-size: 13px; }}
  </style>
</head>
<body>
  <main class="wrap">
    <div class="badge">开源 MVP · 宣传测试可用</div>
    <h1>AI 访问权机器人<br/>Telegram + Discord</h1>
    <p class="lead">
      自带 7 天体验、每日限额、客户记忆、便宜/高级模型分层、Telegram Stars 支付与 Discord 卡密。
      把这个服务部署到 Railway 后，再填入你自己的 Bot Token 与模型 API Key，即可开始内测。
    </p>

    <section class="card">
      <strong>包含能力</strong>
      <ul>
        <li>双端入口：Telegram（aiogram）与 Discord（discord.py），共享同一套业务逻辑与数据库</li>
        <li>7 天免费体验，每个平台用户 ID 只能体验一次；Asia/Shanghai 自然日限额</li>
        <li>体验档便宜模型 / 付费档高级模型；记忆按 token 预算注入且标记为不可信数据</li>
        <li>Telegram Stars 月卡与点数包（幂等入账）；Discord 卡密兑换；跨平台绑定</li>
      </ul>

      <div class="actions">
        <a class="btn btn-primary" href="{deploy_href}" {deploy_attrs}>Deploy on Railway</a>
        <a class="btn btn-secondary" href="{repo_url}" rel="noopener" target="_blank">查看源码</a>
        <a class="btn btn-secondary" href="/health">健康检查</a>
      </div>

      <div class="status">
        <span class="pill"><span class="dot"></span>HTTP 已运行</span>
        <span class="pill">Telegram：{tg_status}</span>
        <span class="pill">Discord：{dc_status}</span>
      </div>
      <p class="lead" style="margin-top:16px;font-size:.95rem">
        {deploy_hint}
      </p>
    </section>

    <footer>
      本页由本仓库的轻量 HTTP 服务提供，不是第三方托管控制台。
      部署后请在 Railway 变量中填写 <code>TELEGRAM_BOT_TOKEN</code> /
      <code>DISCORD_BOT_TOKEN</code> 与 LLM API Key；缺少 Token 时网站仍会保活，对应 Bot 会跳过启动。
    </footer>
  </main>
</body>
</html>
"""


def create_web_app(settings: Settings, *, bots_status: dict[str, str] | None = None) -> web.Application:
    status = bots_status or {"telegram": "未配置", "discord": "未配置"}
    app = web.Application()
    app["settings"] = settings
    app["bots_status"] = status

    async def index(_: web.Request) -> web.Response:
        template_url = (settings.railway_template_url or "").strip()
        repo_url = (settings.public_repo_url or "https://github.com/ELSKYS/ai-access-bot").strip()
        if template_url:
            deploy_href = template_url
            deploy_attrs = 'rel="noopener" target="_blank"'
            deploy_hint = "点击上方按钮即可一键复制到你的 Railway 工作区；部署时按提示填写 Bot Token 与 API Key。"
        else:
            deploy_href = "#"
            deploy_attrs = 'aria-disabled="true"'
            deploy_hint = "一键部署模板链接稍后会写在这里。你也可以先用仓库 README 中的 Railway 说明手动部署。"
        html = LANDING_HTML.format(
            deploy_href=deploy_href,
            deploy_attrs=deploy_attrs,
            repo_url=repo_url,
            tg_status=app["bots_status"].get("telegram", "未知"),
            dc_status=app["bots_status"].get("discord", "未知"),
            deploy_hint=deploy_hint,
        )
        return web.Response(text=html, content_type="text/html", charset="utf-8")

    async def health(_: web.Request) -> web.Response:
        return web.json_response(
            {
                "ok": True,
                "service": "ai-access-bot",
                "telegram": app["bots_status"].get("telegram"),
                "discord": app["bots_status"].get("discord"),
            }
        )

    app.router.add_get("/", index)
    app.router.add_get("/health", health)
    return app


async def start_web_site(settings: Settings, bots_status: dict[str, str]) -> web.AppRunner:
    app = create_web_app(settings, bots_status=bots_status)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=settings.port)
    await site.start()
    return runner
