import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import get_settings

_ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return _ph.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def create_access_token(
    *,
    user_id: UUID,
    username: str,
    is_admin: bool = True,
    expires_minutes: int | None = None,
) -> tuple[str, datetime]:
    settings = get_settings()
    ttl = expires_minutes if expires_minutes is not None else settings.access_token_expire_minutes
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=ttl)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "username": username,
        "is_admin": is_admin,
        "iss": "feedwatch",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": secrets.token_hex(16),
    }
    token = jwt.encode(payload, settings.secret_key, algorithm="HS256")
    return token, expires_at


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(
        token,
        settings.secret_key,
        algorithms=["HS256"],
        issuer="feedwatch",
        options={"require": ["sub", "exp", "iat", "iss"]},
    )


def generate_feed_token() -> tuple[str, str, str]:
    """Generate a revocable private RSS feed token.

    Returns (plaintext_token, sha256_hex_hash, display_prefix).
    """
    raw = f"fwf_{secrets.token_urlsafe(32)}"
    token_hash = hash_feed_token(raw)
    prefix = raw[:12]
    return raw, token_hash, prefix


def hash_feed_token(plaintext_token: str) -> str:
    return hashlib.sha256(plaintext_token.encode("utf-8")).hexdigest()


def verify_feed_token(plaintext_token: str, stored_hash: str | None) -> bool:
    if not plaintext_token or not stored_hash:
        return False
    candidate = hash_feed_token(plaintext_token)
    return hmac.compare_digest(candidate, stored_hash)
