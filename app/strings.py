"""Centralized Chinese user-facing strings."""

from __future__ import annotations

WELCOME = (
    "欢迎使用 AI 访问权助手！\n\n"
    "• 新账号可享 {trial_days} 天免费体验（每日 {daily_limit} 次，北京时间自然日刷新）。\n"
    "• 体验从你发送第一条正式对话时开始计时，发送 /start 不会消耗体验。\n"
    "• 开通月卡或点数后可解锁高级模型与更高每日额度。\n\n"
    "直接发消息即可开始对话，常用命令：\n"
    "/status 查看权益与额度\n"
    "/pay 购买或兑换\n"
    "/help 查看全部命令"
)

HELP = (
    "可用命令：\n"
    "/status - 查看当前权益、到期时间、点数与今日额度\n"
    "/pay - 开通月卡或购买点数（Discord 请用 /redeem 兑换卡密）\n"
    "/redeem <卡密> - 兑换卡密\n"
    "/bind - 生成跨平台绑定码（需先有月卡或点数）\n"
    "/bindcode <绑定码> - 使用绑定码同步另一端权益\n"
    "/memory - 查看当前记住的偏好与摘要\n"
    "/remember <内容> - 记住你的偏好或长期要求\n"
    "/forget - 清空你的对话记忆\n"
    "/terms - 服务条款\n"
    "/paysupport - 支付与售后支持"
)

STATUS_HEADER = "【账号状态】用户 ID: {user_id}"
STATUS_TRIAL_NEW = "体验状态：未开启（首次对话时自动开启 {trial_days} 天免费体验）"
STATUS_TRIAL_ACTIVE = "体验状态：体验中（到期：{until}）"
STATUS_TRIAL_EXPIRED = "体验状态：已结束（到期：{until}）"
STATUS_SUB_ACTIVE = "月卡状态：有效（到期：{until}）"
STATUS_SUB_NONE = "月卡状态：未开通"
STATUS_POINTS = "点数余额：{points} 点"
STATUS_QUOTA = "今日用量：{used} / {limit}（{usage_date}，Asia/Shanghai）"
STATUS_TIER_PAID = "当前模型档：高级模型（付费档）"
STATUS_TIER_FREE = "当前模型档：基础模型（免费/体验档）"
STATUS_TIER_NONE = "当前模型档：不可用（请开通月卡或兑换点数）"
STATUS_BANNED = "账号状态：已被限制使用"

PAY_TELEGRAM = (
    "请选择支付方案（Telegram Stars / XTR）：\n"
    "• 月卡 {days} 天：{monthly_price} Stars（高级模型 + 每日 {paid_limit} 次，不扣点数）\n"
    "• 点数包 {points_size} 点：{points_price} Stars（高级模型，每次成功回复扣 {per_reply} 点）\n\n"
    "支付成功后权益立即到账，可通过 /bind 同步至 Discord。\n"
    "条款：/terms ｜ 售后：/paysupport"
)

PAY_DISCORD = (
    "Discord 端支持卡密兑换与跨平台绑定：\n"
    "• `/redeem <卡密>`：兑换月卡或点数包（卡密由管理员发放）\n"
    "• `/bindcode <绑定码>`：将 Telegram 端购买的月卡/点数同步到当前 Discord 账号"
)

PAY_BTN_MONTHLY = "购买月卡 {days} 天（{price} Stars）"
PAY_BTN_POINTS = "购买点数包 {size} 点（{price} Stars）"

INVOICE_MONTHLY_TITLE = "AI 访问权月卡（{days} 天）"
INVOICE_MONTHLY_DESC = "解锁高级模型与每日 {paid_limit} 次额度，支持跨平台绑定。"
INVOICE_POINTS_TITLE = "AI 访问权点数包（{size} 点）"
INVOICE_POINTS_DESC = "{size} 点高级模型额度，每次成功回复扣 {per_reply} 点。"

PAY_OK_MONTHLY = "支付成功！月卡已激活/续期至 {until}。"
PAY_OK_POINTS = "支付成功！已入账 {points} 点，当前余额 {balance} 点。"
PAY_DUPLICATE = "该笔支付已处理过，权益已到账，不会重复发放。"
PAY_NEEDS_REVIEW = "已收到你的支付凭证，但校验未通过，系统已记录并交由管理员人工核查，请使用 /paysupport 联系。"

PRECHECKOUT_BAD_PAYLOAD = "订单信息无效或已过期，请重新发送 /pay 创建订单。"
PRECHECKOUT_BANNED = "当前账号已被限制，无法完成支付。"
PRECHECKOUT_USER_MISMATCH = "订单与当前账号不匹配，请重新发起支付。"
PRECHECKOUT_BAD_AMOUNT = "订单金额或币种异常，请重新发起支付。"

BANNED_DENY = "你的账号当前已被限制使用。如有疑问请使用 /paysupport。"
TRIAL_EXPIRED_DENY = "你的免费体验已到期，且当前无有效月卡或点数。请发送 /pay 开通月卡，或使用 /redeem 兑换卡密。"
QUOTA_EXCEEDED_DENY = "今日额度已用完（{used}/{limit}，北京时间 {usage_date} 零点刷新）。如需继续使用，请 /pay 或明日再试。"

CHAT_NEED_LLM_KEY = "模型服务暂未配置 API Key，请联系管理员配置后再试（本次未开启体验且未消耗额度）。"
CHAT_PAID_FALLBACK_NOTICE = "提示：高级模型暂不可用，本次已改用基础模型回答，本次不扣点。\n\n"
CHAT_ERROR = "模型服务调用失败，请稍后重试（本次未扣减点数）。"
CHAT_EMPTY_INPUT = "请输入要咨询的内容。"

REDEEM_INVALID = "无效或已使用"
REDEEM_RATE_LIMITED = "尝试过于频繁，请稍后再试。"
REDEEM_OK_MONTHLY = "兑换成功！月卡已激活/续期至 {until}。"
REDEEM_OK_POINTS = "兑换成功！已到账 {points} 点，当前余额 {balance} 点。"

BIND_NEED_PAID = "仅支持已有有效月卡或点数余额的一侧生成绑定码。"
BIND_RATE_LIMITED = "操作过于频繁，请稍后再试。"
BIND_CREATED = (
    "跨平台绑定码（{minutes} 分钟内有效，仅限使用一次）：\n"
    "`{code}`\n\n"
    "请在另一平台对机器人发送：`/bindcode {code}`"
)
BIND_OK = "绑定成功！两端已共享同一账号权益与对话记忆。"
BIND_ALREADY_LINKED = "当前两端已绑定到同一账号，无需重复绑定。"
BIND_INVALID = "绑定码无效、已使用或已过期。"
BIND_SAME_PLATFORM = "不能在同一平台内绑定账号，请在另一平台使用该绑定码。"
BIND_CONFLICT = "绑定失败：两侧账号均存在有效付费权益或当前账号已绑定其他身份，请联系管理员人工合并。"
BIND_BANNED = "绑定失败：相关账号已被限制使用。"

MEMORY_HEADER = "【当前记忆】"
MEMORY_EMPTY = "暂无已保存的记忆。"
MEMORY_SAVED = "已记住：{text}"
MEMORY_CLEARED = "已清空你的全部对话记忆。"
MEMORY_USAGE_HINT = "用法：/remember <需要记住的偏好或要求>"

TERMS = (
    "【服务条款】\n"
    "1. 本服务提供 AI 对话访问权（月卡与点数包均为数字内容服务）。\n"
    "2. 支付成功后权益立即生效；跨平台可通过绑定码同步。\n"
    "3. 每日额度按北京时间（Asia/Shanghai）自然日刷新。\n"
    "4. 禁止滥用或自动化刷取免费体验；违规账号将被限制。\n"
    "5. 如有订单争议请通过 /paysupport 联系客服。"
)

PAYSUPPORT = "【支付与售后支持】\n{contact}\n咨询订单时请附上你的用户 ID（可通过 /status 查看）。"

ADMIN_ONLY = "无管理员权限。"
ADMIN_HELP = (
    "管理员命令：\n"
    "/admin_user <user_id|tg:id|dc:id> - 查看用户详情\n"
    "/admin_quota <user_id> <limit|reset> - 覆盖或恢复每日额度\n"
    "/admin_points <user_id> <delta> - 增减点数\n"
    "/admin_sub <user_id> <days|0> - 开通/续期月卡或关闭月卡\n"
    "/admin_ban <user_id|tg:id|dc:id> <on|off> - 封禁/解封\n"
    "/admin_orders <user_id> - 查看订单\n"
    "/admin_refund <charge_id> - 标记退款并回退权益\n"
    "/admin_gencode <monthly|points> [数量] - 生成卡密\n"
    "/admin_clearmem <user_id> - 清空用户记忆"
)
