"""Staff login."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from app.schemas import LoginIn, LoginOut
from app.security import BAD_LOGIN, authenticate, make_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=LoginOut)
def login(data: LoginIn) -> LoginOut:
    """Username + password -> Bearer token with a role.

    The same message is returned for a wrong username and a wrong password,
    so nobody can find out which staff usernames exist.
    """
    user = authenticate(data.username, data.password)
    if user is None:
        logger.warning("Failed login attempt for username %r", data.username)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=BAD_LOGIN)

    logger.info("Staff %s logged in as %s", user.username, user.role)
    return LoginOut(token=make_token(user), role=user.role, username=user.username)
