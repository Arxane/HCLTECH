"""Authentication (password hashing + bearer session tokens) and role checks.

Only the Python standard library is used:
- passwords: PBKDF2-HMAC-SHA256 with a random salt
- sessions:  random token given to the client, only its SHA-256 hash is stored
"""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel

from .config import settings
from .db import fetch_one, get_db

ROLES = ("buyer", "approver", "finance", "procurement_manager", "admin")
_ITERATIONS = 200_000


class CurrentUser(BaseModel):
    id: int
    company_id: int
    name: str
    email: str
    role: str


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt_hex, digest_hex = stored.split("$")
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), _ITERATIONS)
    return hmac.compare_digest(digest.hex(), digest_hex)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_session(conn, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = (_now() + timedelta(hours=settings.SESSION_HOURS)).isoformat()
    conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?,?,?)",
                 (_token_hash(token), user_id, expires))
    return token


def delete_session(conn, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing bearer token")
    return authorization[7:].strip()


def get_current_user(authorization: str | None = Header(None), conn=Depends(get_db)) -> CurrentUser:
    token = _bearer(authorization)
    row = fetch_one(conn,
                    "SELECT u.id, u.company_id, u.name, u.email, u.role, u.is_active, s.expires_at "
                    "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash=?",
                    (_token_hash(token),))
    if not row or not row["is_active"] or datetime.fromisoformat(row["expires_at"]) < _now():
        raise HTTPException(401, "Invalid or expired session")
    return CurrentUser(**{k: row[k] for k in ("id", "company_id", "name", "email", "role")})


def require_roles(*roles: str):
    """Dependency factory: allow only the listed roles."""
    def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(403, f"Role '{user.role}' is not allowed to do this")
        return user
    return checker
