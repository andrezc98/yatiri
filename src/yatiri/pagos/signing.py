"""HMAC-SHA256 request signing over '<timestamp>.<body>'."""

import hashlib
import hmac


def sign(body: bytes, ts: int, key: bytes) -> str:
    return hmac.new(key, f"{ts}.".encode() + body, hashlib.sha256).hexdigest()


def verify(body: bytes, ts: int, sig: str, key: bytes, now: int, max_skew_s: int = 300) -> bool:
    if abs(now - ts) > max_skew_s:
        return False
    return hmac.compare_digest(sign(body, ts, key), sig)
