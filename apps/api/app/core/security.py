"""Authentication primitives.

Passwords are hashed with Argon2id. Sessions are server-side: the cookie holds a
signed, random token and the database stores only its SHA-256 hash, so a
database leak yields nothing usable. The cookie is `httpOnly` and `SameSite=Lax`,
which is what makes cross-site request forgery impractical for the API.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.core.config import get_settings

_hasher = PasswordHasher(time_cost=2, memory_cost=32 * 1024, parallelism=1)

TOKEN_BYTES = 32
SESSION_MAX_AGE_SECONDS = 14 * 24 * 60 * 60


class PasswordError(Exception):
    """Raised when a password does not match the stored hash."""


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return True


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def generate_token() -> str:
    """A fresh, unguessable session token."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_matches(token: str, token_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), token_hash)


def _serializer() -> URLSafeTimedSerializer:
    settings = get_settings()
    return URLSafeTimedSerializer(settings.session_secret, salt="session")


def sign_token(token: str) -> str:
    """The value stored in the cookie."""
    return _serializer().dumps(token)


def unsign_token(value: str) -> str | None:
    """Recover the raw token from a cookie, or None if it is not ours."""
    if not value:
        return None
    try:
        return _serializer().loads(value, max_age=SESSION_MAX_AGE_SECONDS)
    except (BadSignature, SignatureExpired):
        return None


def session_expiry() -> datetime:
    settings = get_settings()
    return datetime.now(UTC) + timedelta(days=settings.session_ttl_days)


def validate_password_strength(password: str) -> list[str]:
    """Return a list of problems with the password. Empty means acceptable."""
    problems: list[str] = []
    if len(password) < 10:
        problems.append("Use at least 10 characters.")
    if not any(c.isupper() for c in password):
        problems.append("Include an uppercase letter.")
    if not any(c.islower() for c in password):
        problems.append("Include a lowercase letter.")
    if not any(c.isdigit() for c in password):
        problems.append("Include a digit.")
    return problems
