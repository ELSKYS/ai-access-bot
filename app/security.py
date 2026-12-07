"""Security helpers: peppered code hashing, code generation, and HMAC invoice payloads."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass

# Crockford-like unambiguous uppercase alphabet (no 0, O, 1, I, L)
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

SKU_MONTHLY_SHORT = "m30"
SKU_POINTS_SHORT = "p100"
SKU_SHORT_TO_FULL = {
    SKU_MONTHLY_SHORT: "monthly",
    SKU_POINTS_SHORT: "points",
}
SKU_FULL_TO_SHORT = {v: k for k, v in SKU_SHORT_TO_FULL.items()}


def normalize_code(code: str) -> str:
    """Strip whitespace and dashes and uppercase for consistent hashing."""
    return "".join(ch for ch in code.strip().upper() if ch.isalnum())


def hmac_hash(pepper: str, code: str) -> str:
    """Return hex HMAC-SHA256 of a normalized code using the server pepper."""
    if not pepper:
        raise ValueError("CODE_PEPPER must not be empty")
    normalized = normalize_code(code)
    return hmac.new(
        pepper.encode("utf-8"),
        normalized.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def gen_redeem_code(prefix: str = "AA") -> str:
    body = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(12))
    clean_prefix = "".join(ch for ch in prefix.upper() if ch.isalnum()) or "AA"
    return f"{clean_prefix}-{body[:4]}-{body[4:8]}-{body[8:]}"


def gen_bind_code() -> str:
    body = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
    return f"{body[:4]}-{body[4:]}"


@dataclass(frozen=True)
class InvoicePayload:
    user_id: int
    sku: str  # "monthly" | "points"
    expires_at: int
    nonce: str


def _b64url_hmac(secret: str, message: str) -> str:
    digest = hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")[:22]


def sign_invoice_payload(
    secret: str,
    *,
    user_id: int,
    sku: str,
    expires_at: int,
    nonce: str | None = None,
) -> str:
    if not secret:
        raise ValueError("INVOICE_HMAC_SECRET must not be empty")
    short_sku = SKU_FULL_TO_SHORT.get(sku)
    if not short_sku:
        raise ValueError(f"Unsupported sku: {sku}")
    nonce_val = nonce or secrets.token_hex(8)  # 16 hex chars
    body = f"v1.{user_id}.{short_sku}.{expires_at}.{nonce_val}"
    sig = _b64url_hmac(secret, body)
    payload = f"{body}.{sig}"
    if len(payload.encode("utf-8")) > 128:
        raise ValueError(f"Telegram invoice payload exceeds 128 bytes: {len(payload)}")
    return payload


def verify_invoice_payload(
    secret: str,
    payload: str,
    *,
    now: int | None = None,
    check_expiry: bool = True,
) -> InvoicePayload | None:
    if not secret or not payload:
        return None
    parts = payload.split(".")
    if len(parts) != 6 or parts[0] != "v1":
        return None
    _, user_s, short_sku, exp_s, nonce, sig = parts
    sku = SKU_SHORT_TO_FULL.get(short_sku)
    if not sku or not nonce:
        return None
    try:
        user_id = int(user_s)
        expires_at = int(exp_s)
    except ValueError:
        return None

    body = f"v1.{user_id}.{short_sku}.{expires_at}.{nonce}"
    expected = _b64url_hmac(secret, body)
    if not hmac.compare_digest(sig, expected):
        return None

    if check_expiry and now is not None and expires_at < now:
        return None

    return InvoicePayload(user_id=user_id, sku=sku, expires_at=expires_at, nonce=nonce)
