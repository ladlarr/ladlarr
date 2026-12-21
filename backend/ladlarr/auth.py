"""Login and API-key authentication.

Like Sonarr v4, authentication is required. ``forms`` (default) uses one
local account created on first visit; ``external`` trusts a reverse proxy
that authenticates in front of Ladlarr. The API key works in both modes,
as the ``X-Api-Key`` header or the ``apikey`` query parameter.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time

SESSION_COOKIE = "ladlarr_session"
SESSION_DAYS = 30
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt${}${}${}${}${}".format(_N, _R, _P, base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        candidate = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                                   dklen=len(base64.b64decode(digest)))
        return hmac.compare_digest(candidate, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


def make_session(secret: str, user_id: int, days: int = SESSION_DAYS) -> str:
    payload = f"{user_id}.{int(time.time()) + days * 86400}"
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def read_session(secret: str, token: str | None) -> int | None:
    if not token or token.count(".") != 2:
        return None
    user_id, expires, sig = token.split(".")
    expected = hmac.new(secret.encode(), f"{user_id}.{expires}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        if int(expires) < time.time():
            return None
        return int(user_id)
    except ValueError:
        return None


class LoginThrottle:
    """Slows repeated failed logins from one address: after 5 failures,
    each further attempt is refused for a doubling lockout (max 15 min)."""

    def __init__(self, free: int = 5, base: float = 30.0, cap: float = 900.0):
        self.free, self.base, self.cap = free, base, cap
        self.failures: dict[str, tuple[int, float]] = {}

    def retry_after(self, ip: str) -> float:
        count, until = self.failures.get(ip, (0, 0.0))
        return max(0.0, until - time.time())

    def fail(self, ip: str) -> None:
        count, _ = self.failures.get(ip, (0, 0.0))
        count += 1
        lock = 0.0 if count < self.free else min(self.cap, self.base * 2 ** (count - self.free))
        self.failures[ip] = (count, time.time() + lock)

    def succeed(self, ip: str) -> None:
        self.failures.pop(ip, None)
