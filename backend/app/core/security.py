"""PBKDF2-HMAC-SHA256 password hashing, HttpOnly cookie JWT auth, and workspace/facility RBAC."""

from __future__ import annotations

import hashlib
import hmac
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt
from fastapi import Depends, HTTPException, Request, Response, status

from app.core.config import Settings, get_settings

_PBKDF2_ITERATIONS = 600_000
_PBKDF2_PREFIX = "pbkdf2_sha256"


class UserRole(StrEnum):
    """Role-based access control levels."""

    ADMIN = "ADMIN"
    SUPPLY_COORDINATOR = "SUPPLY_COORDINATOR"
    PHARMACIST = "PHARMACIST"
    VIEWER = "VIEWER"


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """Verified user identity extracted from the HttpOnly JWT cookie."""

    username: str
    role: UserRole
    facility_id: int | None
    workspace: str = "demo"


def hash_password(password: str) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 (>=600,000 iterations) and random salt."""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"{_PBKDF2_PREFIX}${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password against stored PBKDF2 hash in constant time."""
    try:
        scheme, iter_str, salt_hex, digest_hex = stored_hash.split("$", 3)
        if scheme != _PBKDF2_PREFIX:
            return False
        iterations = int(iter_str)
        if iterations < _PBKDF2_ITERATIONS:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False

    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def create_access_token(user: AuthenticatedUser, settings: Settings) -> str:
    """Issue a signed HS256 JWT token."""
    now = datetime.now(UTC)
    payload = {
        "sub": user.username,
        "role": user.role.value,
        "facility_id": user.facility_id,
        "ws": user.workspace,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_exp_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.resolve_secret_key(), algorithm="HS256")


def decode_access_token(token: str, settings: Settings) -> AuthenticatedUser:
    """Verify and decode a signed HS256 JWT token."""
    try:
        payload = jwt.decode(token, settings.resolve_secret_key(), algorithms=["HS256"])
        username = str(payload["sub"])
        role = UserRole(str(payload["role"]))
        fac_raw = payload.get("facility_id")
        facility_id = int(fac_raw) if fac_raw is not None else None
        ws = str(payload.get("ws") or "demo")
        if ws not in ("demo", "real"):
            raise ValueError("Invalid workspace claim")
        return AuthenticatedUser(username=username, role=role, facility_id=facility_id, workspace=ws)
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication session",
        ) from exc


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    """Attach JWT inside an HttpOnly SameSite=Lax cookie."""
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=not settings.dev_mode,
        max_age=settings.jwt_exp_minutes * 60,
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    """Clear the HttpOnly authentication cookie."""
    response.delete_cookie(key=settings.cookie_name, path="/", samesite="lax")


def get_current_user(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """Extract and validate authenticated user from HttpOnly session cookie."""
    token = request.cookies.get(settings.cookie_name)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return decode_access_token(token, settings)


def require_roles(*allowed_roles: UserRole) -> Callable[[AuthenticatedUser], AuthenticatedUser]:
    """Dependency enforcing role membership."""

    def _guard(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role.value}' is not authorized for this action",
            )
        return user

    return _guard


def assert_facility_scope(user: AuthenticatedUser, facility_id: int) -> None:
    """Ensure facility-bound roles (PHARMACIST) only mutate their assigned facility."""
    if user.role in (UserRole.ADMIN, UserRole.SUPPLY_COORDINATOR):
        return
    if user.role == UserRole.PHARMACIST and user.facility_id is not None and user.facility_id == facility_id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Cross-facility mutation is restricted to Supply Coordinators or Admins",
    )
