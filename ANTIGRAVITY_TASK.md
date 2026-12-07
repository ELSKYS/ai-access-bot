# 给官方 Antigravity 的执行提示词

你是官方 Antigravity 的执行端。请先用中文输出一份简要计划（要改/建哪些文件、按什么顺序、如何验收），确认后再动手。完成后必须生成 artifacts，至少包含任务完成说明与验证结果。过程中用中文汇报关键进度和最终结果。

## Goal

在本地项目 `/workspace/ai-access-bot` 上，完成可运行的 Telegram + Discord「AI 访问权」机器人 MVP 骨架，供宣传测试。项目里可能已有不完整的 Python 骨架；请审查后补齐或重写到可运行、可测试，不要保留错误残留（例如 `.env.example` 里的 `NODE_ENV`）。不要创建 GitHub 仓库、不要 push、不要真正部署到 Railway、不要编造或填写真实密钥。

## Scope（必须落地）

1. 技术栈：Python + aiogram（Telegram）+ discord.py（Discord）。共享业务逻辑；两个 Bot 入口只负责解析消息、调用领域服务、回传结果。不要在 handler 里直接改表。
2. 开发默认 SQLite（开 WAL），生产可通过环境变量切换 Postgres；用迁移管理 schema。
3. 7 天免费体验：从该身份「第一条将要调用模型且校验通过」的同一事务里开始计时，不要在 `/start` 或加 Bot 时就开始。到期后限制使用。
4. 防滥用：一个平台用户 ID 只能体验一次。把平台身份（identity）与规范用户（user）分开：体验记录绑在 identity 的 `(platform, platform_user_id)` 上，且 `trial_started_at` 一旦非空禁止再开第二段体验。绑定是同步付费权益，不是把两边未用体验合并成一次。
5. 每日限额：默认 40 次（可配置），按 Asia/Shanghai 自然日刷新（应用层用 `ZoneInfo("Asia/Shanghai")` 计算 `usage_date`，不要用 UTC `date()`）。原子递增，避免并发超打，例如：
   ```sql
   INSERT INTO daily_usage (user_id, usage_date, count)
   VALUES (?, ?, 1)
   ON CONFLICT (user_id, usage_date)
   DO UPDATE SET count = daily_usage.count + 1
   WHERE daily_usage.count < ?;
   ```
   影响行数为 0 即已达上限。绑定前各身份限额独立，绑定后共用同一个 user 的限额。
6. 客户记忆：记住偏好、稳定要求和滚动历史摘要；每次调模型时按 token 预算注入（建议 profile / summary / 近期消息分层，可配置上限）。记忆必须标成不可信数据，不要和系统指令写在同一段。超出预算则压缩进摘要并删除过旧原始行。管理员可清空某用户记忆。
7. 模型分层：体验/免费用便宜或免费模型（如 DeepSeek）；付费（月卡或点数）解锁更好模型（Claude/GPT）。统一走可插拔的 OpenAI 兼容 API。`llm` 层不要信任客户端传来的模型名，只按权益档选择配置中的模型。付费模型要有超时、最大输出 token 和成本日志。提供商失败时按配置选择「明确告知后降级」或「直接报错」，不要悄悄降质还按付费承诺。
8. 支付：
   - Telegram Stars：货币 `XTR`。`pre_checkout_query` 只做校验、约 10 秒内应答、不发货。发票 payload 必须服务端签发（含 user、sku、过期、nonce + HMAC）。发货只放在 `successful_payment`，以 `telegram_payment_charge_id` 唯一约束做幂等；重复通知返回成功、不再发放。入账与延长月卡/加点必须同一事务。月卡续费用 `max(now, subscription_until) + 周期`。支持月卡和点数包两种 SKU。被封禁用户预结账 `ok=False`。退款至少留 status 字段和人工入口。
   - Discord：卡密兑换（管理员生成；明文只向管理员展示一次，库里只存加 pepper 的哈希）。一次性兑换必须用 `redeemed_at IS NULL` 的条件更新，不要先 SELECT 再 UPDATE。失败统一提示「无效或已使用」，并按身份限流。
   - 跨平台绑定码：短时（建议 10 分钟）、一次性、只存哈希、限流。建议只允许已有月卡或点数的一侧生成，到另一侧兑换。合并规则：目标几乎无付费权益则可把其 `user_id` 改到发行方，记忆合并到发行方；目标已用过体验则保留体验记录、不重置、不因此拒绝绑定；两侧都有有效月卡或明显点数则拒绝自动合并，留给管理员。
9. 用户管理：记录体验起止、付费状态、每日用量、记忆数据。管理员命令：查用户、调额度、开/关会员、封禁、查订单、生成卡密；所有管理操作写审计日志。
10. 基本体验：`/start`、`/help`、`/status`、`/pay`（或付费入口）、聊天问答、额度用尽/体验过期的友好中文提示。字符串集中管理。
11. 文档：`README.md`（本地运行、环境变量、Railway 部署要点）和 `ARCHITECTURE.md`（模块、表结构、权益状态机、支付与卡密、绑定、模型分层、风险）。`.env.example` 列齐全部必需配置，不要填写真实密钥。`.gitignore` 排除 `.env` 和数据库文件。

## 权益判定顺序（必须按此实现，先到先得）

1. 封禁（身份或规范用户任一为真）→ 拒绝，不调模型，不扣点、不消耗体验。
2. 月卡有效（`now < subscription_until`）→ 付费档模型；使用可配置的付费日限额（默认可高于 40）；有效期内不扣点数。
3. 点数余额 > 0 → 付费档模型；仅在模型调用成功后再扣点（失败不扣）。建议 1 次成功回复扣 1 点，并写账本。
4. 体验中（该 identity 已有 `trial_started_at` 且 `now < trial_ends_at`）→ 便宜模型 + 日限额。
5. 未体验（`trial_started_at` 为空）→ 在本轮请求事务中开启 7 天体验，然后按「体验中」处理。
6. 体验过期且无月卡、无点数 → 拒绝并引导购买/兑换。

日限额在放行之后、调模型之前检查并占位。模型失败时，MVP 可先不回滚日次数，但点数必须成功才扣。

## Constraints

- 不要 push、不要部署、不要购买、不要改 Google 账号安全设置、不要编造密钥。
- 代码与文件名用清晰英文；文档、用户文案、计划与汇报用中文。
- 对 Telegram Stars / Bot Payments 的接口用法按当前官方文档核对。
- 生产并发写入建议在文档中写明应切 Postgres；SQLite 开发需开 WAL。
- 查询记忆必须始终带 `user_id`，禁止裸查「最近一条」。
- 命令权限若弹出 Request Review，只批准本项目目录内合理的安装依赖、跑测试、读写项目文件等操作；不要扩大到无关系统改动。

## Verify

- `python -m pytest`（或项目约定的测试命令）必须通过。测试至少覆盖：权益状态机、日限额原子递增与时区边界（23:59–00:01 Asia/Shanghai）、一 ID 只能体验一次、Stars 幂等入账、卡密一次性兑换、绑定码条件更新与冲突拒绝、记忆注入不与系统指令混写。
- 提供本地运行步骤：复制 `.env.example` 为 `.env`、安装依赖、迁移、分别或同时启动 Telegram / Discord（无 Token 时对应端应安全跳过或给出清晰报错）。
- artifacts 中写清：已实现功能、默认配置（体验天数、每日额度、Stars 价格、预设模型 ID）、如何运行与测试结果、上线前需要用户提供的密钥清单、已知限制与风险。

默认配置建议（可写在配置/文档中，保持可改）：
- 体验 7 天；每日限额 40；付费日限额 120
- 月卡 30 天；点数包 100 点
- Stars 价格可先用占位整数并在 `.env.example` 说明需用户确认
- 免费模型：DeepSeek 类；付费模型：Claude/GPT 类；均通过 OpenAI 兼容 API 配置
