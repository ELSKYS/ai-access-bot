# AI 访问权 Bot（Telegram + Discord MVP）

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template?template=https://github.com/ELSKYS/ai-access-bot)

面向宣传与内测的「AI 访问权」双端机器人骨架，基于 Python 异步架构，共享同一套权益、限额、记忆、模型分层、支付与绑定领域服务：

- **Telegram 端（aiogram 3）**：支持私聊问答、Telegram Stars（`XTR`）购买月卡/点数包、卡密兑换、跨平台绑定、记忆管理与管理员命令。
- **Discord 端（discord.py 2）**：支持私信问答与 `/ask` 斜杠命令、卡密兑换（`/redeem`）、跨平台绑定（`/bind` / `/bindcode`）、记忆管理与管理员命令。
- **双数据库支持**：开发默认 SQLite（自动启用 WAL + `BEGIN IMMEDIATE`），生产通过 `DATABASE_URL` 无缝切换 PostgreSQL，配合 Alembic 管理表结构迁移。

---

## 核心特性

1. **7 天免费体验与防滥用**：发送 `/start` 或 `/pay` 不开启体验；仅在身份「第一条将要调用模型且校验通过」的同一事务中通过 `WHERE trial_started_at IS NULL` 条件开启体验。体验周期绑定到 `(platform, platform_user_id)`，每个平台账号只能体验一次。
2. **Asia/Shanghai 自然日原子限额**：每日限额（体验/免费默认 40 次，付费默认 120 次）基于 `ZoneInfo("Asia/Shanghai")` 计算 `usage_date`，使用 `INSERT ... ON CONFLICT DO UPDATE ... WHERE count < limit RETURNING count` 原子占位，避免并发超打。
3. **权益优先级（先到先得）**：封禁 → 有效月卡（不扣点） → 点数余额 > 0（付费模型，成功回复后扣点） → 体验中（免费模型） → 未体验（开启体验） → 过期拒绝。
4. **分层客户记忆**：`profile`（偏好/要求）、滚动 `summary` 与 `recent` 近期消息按 token 预算注入；系统提示与记忆数据严格分条，`[UNTRUSTED MEMORY DATA]` 显式标记为不可信背景数据；超预算自动压缩进摘要并删除过旧原始行。
5. **模型分层与成本日志**：模型 ID 严格由服务端按权益档从配置读取，不信任客户端传参；每次调用记录 token 与微美元成本到 `llm_calls`；付费模型失败按 `LLM_PAID_FAILURE_POLICY` 处理（`fallback_notice` 明确提示后降级且不扣点，或 `error` 直接报错）。
6. **支付与卡密**：
   - **Telegram Stars（`XTR`）**：服务端 HMAC 签发 128 字节内 `invoice_payload`；`pre_checkout_query` 只做校验、不发货；`successful_payment` 以 `telegram_payment_charge_id` 唯一约束做幂等，并与月卡续期（`max(now, subscription_until) + 30d`）/加点同一事务完成；支持退款状态与管理员回退入口。
   - **卡密兑换**：生成后明文只向管理员展示一次，数据库仅存 `HMAC-SHA256(pepper, code)`；兑换采用 `WHERE redeemed_at IS NULL` 条件更新 + 身份限流，失败统一提示「无效或已使用」。
7. **跨平台绑定码**：10 分钟有效、一次性、仅存哈希、限流；仅持有有效月卡或点数的一侧可生成；目标几乎无付费权益时将 `identity.user_id` 与记忆合并到发行方（保留其原有体验记录，不重置）；双端均有有效付费权益则拒绝自动合并。

---

## 本地运行步骤

### 1. 准备环境变量

```bash
cp .env.example .env
```

生成两个随机密钥并填入 `.env` 的 `INVOICE_HMAC_SECRET` 与 `CODE_PEPPER`：

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

根据需要填写 `TELEGRAM_BOT_TOKEN`、`DISCORD_BOT_TOKEN`、`LLM_FREE_API_KEY`、`LLM_PAID_API_KEY` 及管理员 ID。

### 2. 创建虚拟环境并安装依赖

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

### 3. 执行数据库迁移

```bash
.venv/bin/python -m app.db.migrate
```

默认会在 `./data/ai_access.db` 生成 SQLite 数据库并启用 WAL 模式。

### 4. 启动机器人

```bash
# 同时启动 HTTP 落地页 + 已配置 Token 的平台（缺失 Token 时跳过对应 Bot，HTTP 仍保活）
.venv/bin/python -m app.main

# 仅本地跑 Bot、不启 HTTP
.venv/bin/python -m app.main --no-web

# 仅启动 Telegram 或仅启动 Discord
.venv/bin/python -m app.main --only telegram
.venv/bin/python -m app.main --only discord
```

### 5. 运行测试

```bash
.venv/bin/python -m pytest -v
```

---

## 环境变量说明

全部必需与可选配置均列在 `.env.example` 中（不含真实密钥）：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `APP_ENV` | `development` | 运行环境标识 |
| `LOG_LEVEL` | `INFO` | 日志级别 |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/ai_access.db` | 数据库连接串；生产可填 Postgres URL（兼容 `postgres://`） |
| `AUTO_MIGRATE` | `false` | 启动时是否自动运行 `alembic upgrade head` |
| `TIMEZONE` | `Asia/Shanghai` | 日限额自然日与展示时区 |
| `TELEGRAM_BOT_TOKEN` | 空 | Telegram Bot Token（留空则跳过 Telegram） |
| `TELEGRAM_ADMIN_IDS` | 空 | 逗号分隔的 Telegram 数字用户 ID |
| `DISCORD_BOT_TOKEN` | 空 | Discord Bot Token（留空则跳过 Discord） |
| `DISCORD_ADMIN_IDS` | 空 | 逗号分隔的 Discord 用户 Snowflake ID |
| `DISCORD_GUILD_IDS` | 空 | 可选，指定 Guild ID 加速斜杠命令同步 |
| `PORT` | `8080` | HTTP 监听端口（Railway 会注入） |
| `PUBLIC_REPO_URL` | 本仓库 URL | 落地页「查看源码」链接 |
| `RAILWAY_TEMPLATE_URL` | 一键链接 | 落地页 Deploy 按钮；默认 `https://railway.com/new/template?template=https://github.com/ELSKYS/ai-access-bot` |
| `INVOICE_HMAC_SECRET` | 可自动生成 | Telegram Stars 发票 payload HMAC 密钥 |
| `CODE_PEPPER` | 可自动生成 | 卡密与绑定码 HMAC-SHA256 pepper |
| `TRIAL_DAYS` | `7` | 新平台身份免费体验天数 |
| `DAILY_LIMIT_TRIAL` | `40` | 免费/体验档每日对话上限 |
| `DAILY_LIMIT_PAID` | `120` | 付费档（月卡/点数）每日对话上限 |
| `POINTS_PER_REPLY` | `1` | 点数模式每次成功回复扣除点数 |
| `SUBSCRIPTION_DAYS` | `30` | 月卡单次开通/续期天数 |
| `POINTS_PACK_SIZE` | `100` | 点数包单次发放点数 |
| `STARS_PRICE_MONTHLY` | `300` | 月卡 Telegram Stars 价格（占位整数，上线前需确认） |
| `STARS_PRICE_POINTS` | `150` | 点数包 Telegram Stars 价格（占位整数，上线前需确认） |
| `INVOICE_TTL_MINUTES` | `30` | Stars 发票预结账有效期（分钟） |
| `LLM_FREE_BASE_URL` | `https://api.deepseek.com/v1` | 免费档 OpenAI 兼容 API 基地址 |
| `LLM_FREE_API_KEY` | 空 | 免费档 API Key |
| `LLM_FREE_MODEL` | `deepseek-chat` | 免费档模型 ID |
| `LLM_FREE_TIMEOUT_SECONDS` | `30` | 免费档超时（秒） |
| `LLM_FREE_MAX_OUTPUT_TOKENS` | `800` | 免费档最大输出 token |
| `LLM_FREE_INPUT_USD_PER_MTOK` | `0.27` | 免费档输入单价（USD / 1M tokens） |
| `LLM_FREE_OUTPUT_USD_PER_MTOK` | `1.10` | 免费档输出单价（USD / 1M tokens） |
| `LLM_PAID_BASE_URL` | `https://openrouter.ai/api/v1` | 付费档 OpenAI 兼容 API 基地址 |
| `LLM_PAID_API_KEY` | 空 | 付费档 API Key |
| `LLM_PAID_MODEL` | `anthropic/claude-sonnet-4.5` | 付费档模型 ID（请按服务商确认） |
| `LLM_PAID_TIMEOUT_SECONDS` | `60` | 付费档超时（秒） |
| `LLM_PAID_MAX_OUTPUT_TOKENS` | `1500` | 付费档最大输出 token |
| `LLM_PAID_INPUT_USD_PER_MTOK` | `3.0` | 付费档输入单价（USD / 1M tokens） |
| `LLM_PAID_OUTPUT_USD_PER_MTOK` | `15.0` | 付费档输出单价（USD / 1M tokens） |
| `LLM_PAID_FAILURE_POLICY` | `fallback_notice` | 付费模型失败策略：`fallback_notice` 或 `error` |
| `MEMORY_PROFILE_TOKEN_BUDGET` | `300` | 用户偏好/要求预算（估算 token） |
| `MEMORY_SUMMARY_TOKEN_BUDGET` | `600` | 滚动摘要预算（估算 token） |
| `MEMORY_RECENT_TOKEN_BUDGET` | `1500` | 近期消息预算（估算 token） |
| `MEMORY_MAX_RECENT_MESSAGES` | `20` | 近期消息最大保留条数 |
| `BIND_CODE_TTL_MINUTES` | `10` | 跨平台绑定码有效期（分钟） |
| `BIND_TARGET_POINTS_TOLERANCE` | `5` | 目标端允许自动合并的残留点数阈值 |
| `RATE_LIMIT_WINDOW_SECONDS` | `600` | 兑换/绑定限流窗口（秒） |
| `REDEEM_MAX_ATTEMPTS` | `5` | 窗口内卡密兑换最大尝试次数 |
| `BIND_MAX_ATTEMPTS` | `5` | 窗口内绑定码兑换最大尝试次数 |
| `BIND_MAX_CREATES` | `3` | 窗口内绑定码生成最大次数 |
| `REDEEM_CODE_PREFIX` | `AA` | 卡密前缀 |
| `SUPPORT_CONTACT` | `请通过管理员渠道联系客服` | `/paysupport` 展示的客服说明 |

---

## 一键部署（推荐）

点击上方 **Deploy on Railway** 按钮（或打开 `RAILWAY_TEMPLATE_URL`）：

1. 用公开仓库 `ELSKYS/ai-access-bot` 在你的 Railway 工作区创建应用服务（Dockerfile 已就绪）。
2. 添加 Railway PostgreSQL，并把应用的 `DATABASE_URL` 设为 `${{Postgres.DATABASE_URL}}`。
3. 填写你自己的密钥（不要提交进仓库）：
   - `TELEGRAM_BOT_TOKEN` / `TELEGRAM_ADMIN_IDS`（可选）
   - `DISCORD_BOT_TOKEN` / `DISCORD_ADMIN_IDS`（可选）
   - `LLM_FREE_API_KEY`、`LLM_PAID_API_KEY`（以及可选的模型 ID / Stars 价格）
4. `INVOICE_HMAC_SECRET` 与 `CODE_PEPPER` 建议写入服务变量（可用 `secret()` 生成）；若缺失，进程启动时也会自动生成临时值（重启会变）。
5. 部署完成后打开公网域名：落地页说明产品，`/health` 用于健康检查。未填 Bot Token 时网站仍会保活，对应 Bot 会跳过启动。

> **一键入口（当前）**：上方按钮打开 Railway，并用公开仓库 `https://github.com/ELSKYS/ai-access-bot` 作为模板源。
>
> **正式 Marketplace 模板**（自动带 Postgres + 变量表单）需要先把 Railway 账号的 GitHub App 授权到 `ELSKYS`，然后再执行 `railway templates create` / `railway templates publish`。
>
> 正式模板发布前，别人也可以：打开按钮 → 用本仓库创建服务 → 再添加 Postgres，并把 `DATABASE_URL` 设为 `${{Postgres.DATABASE_URL}}`，同时填写 Bot Token 与 LLM Key。


## Railway 手动部署要点

1. **务必使用 PostgreSQL**：SQLite 仅适合本地开发；生产请挂载 Railway PostgreSQL，并将 `DATABASE_URL` 设为 `${{Postgres.DATABASE_URL}}`（代码会把 `postgres://` / `postgresql://` 规范化为 `postgresql+asyncpg://`）。
2. **Dockerfile + railway.toml**：
   - Pre-deploy：`python -m app.db.migrate`
   - Start：`python -m app.main`（同时监听 `PORT` 提供 `/` 与 `/health`，并按 Token 启动 Bot）
   - Healthcheck：`/health`
3. **单实例 Polling**：Telegram `start_polling` 与 Discord Gateway 请保持 **1 个副本**，不要多副本同时跑。
4. 进程在缺少 Bot Token 时**不会退出**，只会跳过对应 Bot，方便先上线落地页再补密钥。

---

## Bot 平台后台配置提示

- **Telegram（@BotFather）**：
  - 创建 Bot 获取 Token；Stars（`XTR`）无需配置第三方支付 Provider Token。
  - 建议配置命令菜单：`start`, `help`, `status`, `pay`, `redeem`, `bind`, `bindcode`, `memory`, `remember`, `forget`, `terms`, `paysupport`。
- **Discord Developer Portal**：
  - 开启 Bot 并授予 `applications.commands` 与 `bot` scope 邀请进服务器。
  - 私信（DM）与斜杠命令 `/ask` 均不依赖 Privileged `MESSAGE CONTENT INTENT`；若未来扩展群聊 `@Bot` 自动回复，才需要开启该权限。
