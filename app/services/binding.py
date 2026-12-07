"""Cross-platform short-lived one-time binding code & account merge service."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import strings
from app.config import Settings
from app.db.engine import for_update
from app.security import gen_bind_code, hmac_hash
from app.services.audit import write_audit, write_audit_in_tx
from app.services.identity import IdentityRecord
from app.services.memory import truncate_to_tokens
from app.services.ratelimit import RateLimitService
from app.timeutil import now_ts


@dataclass(frozen=True)
class BindCreateResult:
    ok: bool
    message: str
    code: str | None = None


@dataclass(frozen=True)
class BindRedeemResult:
    ok: bool
    message: str


class _BindReject(Exception):
    def __init__(self, reason: str, message: str):
        self.reason = reason
        self.message = message


class BindingService:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        ratelimit: RateLimitService,
        clock: Callable[[], int] = now_ts,
    ):
        self.engine = engine
        self.settings = settings
        self.ratelimit = ratelimit
        self.clock = clock

    async def create(self, issuer: IdentityRecord) -> BindCreateResult:
        if issuer.is_banned or issuer.user_is_banned:
            return BindCreateResult(ok=False, message=strings.BANNED_DENY)

        now = self.clock()
        has_sub = issuer.subscription_until is not None and issuer.subscription_until > now
        has_pts = issuer.points_balance > 0
        if not (has_sub or has_pts):
            return BindCreateResult(ok=False, message=strings.BIND_NEED_PAID)

        allowed = await self.ratelimit.hit(
            f"bind_create:{issuer.platform}:{issuer.platform_user_id}",
            max_attempts=self.settings.bind_max_creates,
            window_seconds=self.settings.rate_limit_window_seconds,
        )
        if not allowed:
            return BindCreateResult(ok=False, message=strings.BIND_RATE_LIMITED)

        code = gen_bind_code()
        code_hash = hmac_hash(self.settings.code_pepper, code)
        expires_at = now + self.settings.bind_code_ttl_minutes * 60

        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO binding_codes (
                        code_hash, issuer_user_id, issuer_identity_id, created_at, expires_at
                    ) VALUES (:h, :iuid, :iiid, :now, :exp)
                    """
                ),
                {
                    "h": code_hash,
                    "iuid": issuer.user_id,
                    "iiid": issuer.id,
                    "now": now,
                    "exp": expires_at,
                },
            )
            await write_audit_in_tx(
                conn,
                actor=f"{issuer.platform}:{issuer.platform_user_id}",
                action="bind_create",
                target=f"user:{issuer.user_id}",
                detail={"expires_at": expires_at},
                now=now,
            )

        return BindCreateResult(
            ok=True,
            code=code,
            message=strings.BIND_CREATED.format(
                minutes=self.settings.bind_code_ttl_minutes,
                code=code,
            ),
        )

    async def redeem(self, target: IdentityRecord, raw_code: str) -> BindRedeemResult:
        if target.is_banned or target.user_is_banned:
            return BindRedeemResult(ok=False, message=strings.BIND_BANNED)

        allowed = await self.ratelimit.hit(
            f"bind_redeem:{target.platform}:{target.platform_user_id}",
            max_attempts=self.settings.bind_max_attempts,
            window_seconds=self.settings.rate_limit_window_seconds,
        )
        if not allowed:
            return BindRedeemResult(ok=False, message=strings.BIND_RATE_LIMITED)

        clean = raw_code.strip()
        if not clean:
            return BindRedeemResult(ok=False, message=strings.BIND_INVALID)

        code_hash = hmac_hash(self.settings.code_pepper, clean)
        now = self.clock()
        lock_clause = for_update(self.engine)

        try:
            async with self.engine.begin() as conn:
                b_row = (
                    await conn.execute(
                        text(
                            """
                            UPDATE binding_codes
                            SET used_at = :now, used_by_identity_id = :tiid
                            WHERE code_hash = :h
                              AND used_at IS NULL
                              AND expires_at > :now
                            RETURNING id, issuer_user_id, issuer_identity_id
                            """
                        ),
                        {"now": now, "tiid": target.id, "h": code_hash},
                    )
                ).mappings().first()

                if b_row is None:
                    return BindRedeemResult(ok=False, message=strings.BIND_INVALID)

                issuer_user_id = int(b_row["issuer_user_id"])
                issuer_identity_id = int(b_row["issuer_identity_id"])

                # Fetch issuer identity and lock both users in deterministic ID order
                uid_first, uid_second = sorted({issuer_user_id, target.user_id}) if issuer_user_id != target.user_id else (issuer_user_id, issuer_user_id)
                u1 = (
                    await conn.execute(
                        text(f"SELECT * FROM users WHERE id = :uid{lock_clause}"),
                        {"uid": uid_first},
                    )
                ).mappings().first()
                u2 = u1 if uid_first == uid_second else (
                    await conn.execute(
                        text(f"SELECT * FROM users WHERE id = :uid{lock_clause}"),
                        {"uid": uid_second},
                    )
                ).mappings().first()

                users_by_id = {int(u1["id"]): u1, int(u2["id"]): u2}
                issuer_user = users_by_id[issuer_user_id]
                target_user = users_by_id[target.user_id]

                issuer_ident = (
                    await conn.execute(
                        text(f"SELECT * FROM identities WHERE id = :iid{lock_clause}"),
                        {"iid": issuer_identity_id},
                    )
                ).mappings().first()
                target_ident = (
                    await conn.execute(
                        text(f"SELECT * FROM identities WHERE id = :iid{lock_clause}"),
                        {"iid": target.id},
                    )
                ).mappings().first()

                if int(issuer_ident["user_id"]) != issuer_user_id:
                    raise _BindReject("stale_issuer", strings.BIND_INVALID)

                actual_target_uid = int(target_ident["user_id"])
                if actual_target_uid == issuer_user_id:
                    raise _BindReject("already_linked", strings.BIND_ALREADY_LINKED)

                if str(issuer_ident["platform"]) == str(target_ident["platform"]):
                    raise _BindReject("same_platform", strings.BIND_SAME_PLATFORM)

                if (
                    bool(issuer_user["is_banned"])
                    or bool(issuer_ident["is_banned"])
                    or bool(target_user["is_banned"])
                    or bool(target_ident["is_banned"])
                ):
                    raise _BindReject("banned", strings.BIND_BANNED)

                # Reject if target canonical user already owns multiple identities
                ident_count = (
                    await conn.execute(
                        text("SELECT COUNT(*) FROM identities WHERE user_id = :tuid"),
                        {"tuid": actual_target_uid},
                    )
                ).scalar_one()
                if int(ident_count) > 1:
                    raise _BindReject("multi_identity_target", strings.BIND_CONFLICT)

                # Reject if target also holds active paid subscription or significant points
                t_sub = target_user["subscription_until"]
                t_sub_active = t_sub is not None and int(t_sub) > now
                t_pts = int(target_user["points_balance"])
                if t_sub_active or t_pts > self.settings.bind_target_points_tolerance:
                    raise _BindReject("paid_conflict", strings.BIND_CONFLICT)

                # Safe to merge target identity (preserving its trial_started_at / trial_ends_at)
                await conn.execute(
                    text("UPDATE identities SET user_id = :iuid WHERE id = :tid"),
                    {"iuid": issuer_user_id, "tid": target.id},
                )

                if t_pts > 0:
                    await conn.execute(
                        text(
                            "UPDATE users SET points_balance = points_balance + :pts WHERE id = :iuid"
                        ),
                        {"pts": t_pts, "iuid": issuer_user_id},
                    )
                    await conn.execute(
                        text("UPDATE users SET points_balance = 0 WHERE id = :tuid"),
                        {"tuid": actual_target_uid},
                    )
                    await conn.execute(
                        text(
                            """
                            INSERT INTO points_ledger (user_id, delta, reason, ref, created_at)
                            VALUES (:uid, :delta, 'bind_merge', :ref, :now)
                            """
                        ),
                        {
                            "uid": issuer_user_id,
                            "delta": t_pts,
                            "ref": f"from_user:{actual_target_uid}",
                            "now": now,
                        },
                    )
                    await conn.execute(
                        text(
                            """
                            INSERT INTO points_ledger (user_id, delta, reason, ref, created_at)
                            VALUES (:uid, :delta, 'bind_merge', :ref, :now)
                            """
                        ),
                        {
                            "uid": actual_target_uid,
                            "delta": -t_pts,
                            "ref": f"to_user:{issuer_user_id}",
                            "now": now,
                        },
                    )

                # Migrate memory messages & profile
                await conn.execute(
                    text("UPDATE memory_messages SET user_id = :iuid WHERE user_id = :tuid"),
                    {"iuid": issuer_user_id, "tuid": actual_target_uid},
                )
                t_prof = (
                    await conn.execute(
                        text(
                            "SELECT preferences, requirements, summary FROM memory_profiles WHERE user_id = :tuid"
                        ),
                        {"tuid": actual_target_uid},
                    )
                ).mappings().first()
                if t_prof is not None:
                    i_prof = (
                        await conn.execute(
                            text(
                                "SELECT preferences, requirements, summary FROM memory_profiles WHERE user_id = :iuid"
                            ),
                            {"iuid": issuer_user_id},
                        )
                    ).mappings().first()
                    merged_pref = _merge_text_field(
                        str(i_prof["preferences"]) if i_prof else "",
                        str(t_prof["preferences"] or ""),
                        self.settings.memory_profile_token_budget,
                    )
                    merged_req = _merge_text_field(
                        str(i_prof["requirements"]) if i_prof else "",
                        str(t_prof["requirements"] or ""),
                        self.settings.memory_profile_token_budget,
                    )
                    merged_sum = _merge_text_field(
                        str(i_prof["summary"]) if i_prof else "",
                        str(t_prof["summary"] or ""),
                        self.settings.memory_summary_token_budget,
                    )
                    await conn.execute(
                        text(
                            """
                            INSERT INTO memory_profiles (user_id, preferences, requirements, summary, updated_at)
                            VALUES (:uid, :pref, :req, :sum, :now)
                            ON CONFLICT (user_id)
                            DO UPDATE SET preferences = :pref, requirements = :req, summary = :sum, updated_at = :now
                            """
                        ),
                        {
                            "uid": issuer_user_id,
                            "pref": merged_pref,
                            "req": merged_req,
                            "sum": merged_sum,
                            "now": now,
                        },
                    )
                    await conn.execute(
                        text("DELETE FROM memory_profiles WHERE user_id = :tuid"),
                        {"tuid": actual_target_uid},
                    )

                await conn.execute(
                    text("UPDATE users SET merged_into_user_id = :iuid WHERE id = :tuid"),
                    {"iuid": issuer_user_id, "tuid": actual_target_uid},
                )
                await write_audit_in_tx(
                    conn,
                    actor=f"{target.platform}:{target.platform_user_id}",
                    action="bind_merge",
                    target=f"user:{issuer_user_id}",
                    detail={
                        "from_user_id": actual_target_uid,
                        "target_identity_id": target.id,
                        "transferred_points": t_pts,
                    },
                    now=now,
                )
                return BindRedeemResult(ok=True, message=strings.BIND_OK)
        except _BindReject as rej:
            await write_audit(
                self.engine,
                actor=f"{target.platform}:{target.platform_user_id}",
                action="bind_rejected",
                target=f"user:{target.user_id}",
                detail={"reason": rej.reason},
                now=now,
            )
            return BindRedeemResult(ok=False, message=rej.message)


def _merge_text_field(primary: str, secondary: str, budget: int) -> str:
    p = primary.strip()
    s = secondary.strip()
    if not s:
        return p
    tagged = f"[来自另一平台] {s}"
    combined = f"{p}\n{tagged}".strip() if p else tagged
    return truncate_to_tokens(combined, budget, keep_tail=True)
