"""Security helpers.

Ticket QR text = "<ticket_id>.<sig>"
  sig = HMAC-SHA256(TICKET_SECRET, ticket_id), hex, first 16 characters.

Why HMAC and not a random token in the database?
  * The QR holds no personal data - just the ID and a short tag.
  * The gate can throw away a wrong signature before touching the database.
  * Nobody can make a working QR without TICKET_SECRET.

(JWT staff login lives in this file too, from phase 3.)
"""

from __future__ import annotations

import hmac
from datetime import timedelta
from hashlib import sha256
from typing import NamedTuple

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings
from app.timeutils import now_utc

SIG_LENGTH = 16


def ticket_signature(ticket_id: str) -> str:
    """Short HMAC tag for one ticket ID."""
    digest = hmac.new(
        settings.ticket_secret.encode("utf-8"),
        ticket_id.encode("utf-8"),
        sha256,
    ).hexdigest()
    return digest[:SIG_LENGTH]


def ticket_qr_text(ticket_id: str) -> str:
    """What we draw inside the ticket QR code."""
    return f"{ticket_id}.{ticket_signature(ticket_id)}"


def parse_ticket_qr(qr_text: str) -> str | None:
    """Return the ticket ID if the QR text is well formed and correctly signed.

    Returns None for anything else (random text, edited signature, no dot).
    `hmac.compare_digest` is used so the check takes the same time whatever
    the input - a plain `==` can leak the right signature byte by byte.
    """
    text = (qr_text or "").strip()
    if text.count(".") != 1:
        return None
    ticket_id, signature = text.split(".", 1)
    if not ticket_id or not signature:
        return None
    if not hmac.compare_digest(signature, ticket_signature(ticket_id)):
        return None
    return ticket_id


# --------------------------------------------------------------------------
# staff login (JWT)
# --------------------------------------------------------------------------

ROLE_ADMIN = "admin"
ROLE_GATE = "gate"
JWT_ALGORITHM = "HS256"
BAD_LOGIN = "Wrong username or password."
NOT_LOGGED_IN = "Please log in."
NOT_ALLOWED = "You are not allowed to do this."


class StaffUser(NamedTuple):
    """Who is making the request."""

    username: str
    role: str


def check_password(given: str, expected: str) -> bool:
    """Compare two passwords in constant time.

    `==` on strings stops at the first wrong character, so the time it takes
    leaks how much of the password was right. `compare_digest` does not.
    """
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def authenticate(username: str, password: str) -> StaffUser | None:
    """Check the two staff logins from .env. Returns None if nothing matches."""
    candidates = (
        (settings.admin_username, settings.admin_password, ROLE_ADMIN),
        (settings.gate_username, settings.gate_password, ROLE_GATE),
    )
    found: StaffUser | None = None
    for name, secret, role in candidates:
        # Both checks always run, so a wrong username and a wrong password
        # take the same time.
        name_ok = check_password(username, name)
        password_ok = check_password(password, secret)
        if name_ok and password_ok:
            found = StaffUser(username=name, role=role)
    return found


def make_token(user: StaffUser) -> str:
    """Signed Bearer token that expires after JWT_HOURS."""
    issued = now_utc()
    payload = {
        "sub": user.username,
        "role": user.role,
        "iat": int(issued.timestamp()),
        "exp": int((issued + timedelta(hours=settings.jwt_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def read_token(token: str) -> StaffUser:
    """Check a token's signature and expiry. Raises 401 if it is no good."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has ended. Please log in again.",
        ) from None
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=NOT_LOGGED_IN
        ) from None

    username = payload.get("sub")
    role = payload.get("role")
    if not isinstance(username, str) or role not in (ROLE_ADMIN, ROLE_GATE):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=NOT_LOGGED_IN)
    return StaffUser(username=username, role=role)


_bearer = HTTPBearer(auto_error=False)


def current_staff(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> StaffUser:
    """FastAPI dependency: any logged-in staff member."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=NOT_LOGGED_IN)
    return read_token(credentials.credentials)


def require_admin(user: StaffUser = Depends(current_staff)) -> StaffUser:
    """Only the admin role."""
    if user.role != ROLE_ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_ALLOWED)
    return user


def require_gate(user: StaffUser = Depends(current_staff)) -> StaffUser:
    """Gate staff, and admins too (an admin can do everything)."""
    if user.role not in (ROLE_GATE, ROLE_ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_ALLOWED)
    return user
