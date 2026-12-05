"""Local accounts (scrypt), roles and API keys. The app binds to 127.0.0.1 by default."""
from __future__ import annotations

import hashlib
import hmac
import secrets

from . import db

ROLES = ("admin", "member", "viewer")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, dk_hex = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2 ** 14, r=8, p=1, dklen=32)
    return hmac.compare_digest(dk.hex(), dk_hex)


def create_user(username: str, password: str, role: str = "member") -> int:
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    return db.val("INSERT INTO users(username, password_hash, role) VALUES (%s,%s,%s) RETURNING id",
                  (username, hash_password(password), role))


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def authenticate(username: str, password: str) -> dict | None:
    u = db.q1("SELECT * FROM users WHERE username=%s", (username,))
    if not u:
        verify_password(password, _DUMMY_HASH)
        return None
    if verify_password(password, u["password_hash"]):
        db.x("UPDATE users SET last_login_at=now() WHERE id=%s", (u["id"],))
        return u
    return None


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_api_key(user_id: int, name: str) -> str:
    key = "sk_scout_" + secrets.token_urlsafe(32)
    db.x("INSERT INTO api_keys(user_id, name, prefix, key_hash) VALUES (%s,%s,%s,%s)",
         (user_id, name, key[:14], _key_hash(key)))
    return key


def user_for_key(key: str) -> dict | None:
    row = db.q1(
        """SELECT u.id, u.username, u.role FROM api_keys k JOIN users u ON u.id=k.user_id
           WHERE k.key_hash=%s AND k.revoked_at IS NULL""", (_key_hash(key),))
    if row:
        db.x("UPDATE api_keys SET last_used_at=now() WHERE key_hash=%s", (_key_hash(key),))
    return row


def ensure_admin(username: str, password: str | None) -> str | None:
    """Create the first admin when the users table is empty. Returns the generated password if any."""
    if db.val("SELECT count(*) FROM users"):
        return None
    generated = None
    if not password:
        generated = password = secrets.token_urlsafe(12)
    create_user(username, password, "admin")
    return generated
