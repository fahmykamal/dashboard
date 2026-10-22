"""Shared API dependencies.

Tenant isolation is enforced in four layers (docs/06-security.md section 3). The
one implemented here is the application layer: every query is scoped by
`tenant_id`, and the tenant comes from the session, never from the request.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_token, unsign_token
from app.db.models import Session as SessionRecord
from app.db.models import Tenant, User
from app.db.session import get_db

SESSION_COOKIE = "dashboard_session"


@dataclass
class Principal:
    user: User
    tenant: Tenant


def _extract_token(request: Request) -> str | None:
    settings = get_settings()
    raw = request.cookies.get(settings.session_cookie_name)
    if raw:
        token = unsign_token(raw)
        if token:
            return token
    # Fall back to a bearer token, for API clients that cannot hold cookies.
    header = request.headers.get("authorization")
    if header and header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def get_principal(
    request: Request,
    db: Session = Depends(get_db),
) -> Principal:
    token = _extract_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to continue.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    record = db.scalar(select(SessionRecord).where(SessionRecord.token_hash == hash_token(token)))
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has expired. Sign in again.",
        )

    user = db.get(User, record.user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session is no longer valid.",
        )

    tenant = db.get(Tenant, user.tenant_id)
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This workspace is not available.",
        )

    request.state.principal = Principal(user=user, tenant=tenant)
    return request.state.principal


def current_user(principal: Principal = Depends(get_principal)) -> User:
    return principal.user


def current_tenant(principal: Principal = Depends(get_principal)) -> Tenant:
    return principal.tenant


def current_tenant_id(principal: Principal = Depends(get_principal)) -> str:
    return principal.tenant.id


def require_owner(principal: Principal = Depends(get_principal)) -> Principal:
    if principal.user.role not in {"owner", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a workspace owner can do this.",
        )
    return principal
