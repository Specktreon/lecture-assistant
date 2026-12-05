"""Salted, keyed hashes for pseudonymous identifiers (never store raw emails or IPs)."""

import hashlib
import hmac


def keyed_hash(salt: str, value: str) -> str:
    """HMAC-SHA256 of a normalized value, hex encoded. Stable for a given salt."""
    return hmac.new(salt.encode(), value.strip().lower().encode(), hashlib.sha256).hexdigest()


def token_hash(token: str) -> str:
    """Unkeyed SHA-256 for high-entropy random tokens (invitation tokens)."""
    return hashlib.sha256(token.encode()).hexdigest()
