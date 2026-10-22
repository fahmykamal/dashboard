"""Authentication endpoints.

Sessions are server-side. The cookie is `httpOnly` + `SameSite=Lax`, and the
database stores only the token's hash.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_principal
from app.core.config import get_settings
from app.core.security import (
    generate_token,
    hash_password,
    hash_token,
    session_expiry,
    sign_token,
    unsign_token,
    validate_password_strength,
    verify_password,
)
from app.db.models import Session as SessionRecord
from app.db.models import Tenant, User
from app.db.session import get_db
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    TenantResponse,
    UserResponse,
)
from app.services.audit import record_audit

router = APIRouter(prefix="/auth", tags=["auth"])

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    slug = _SLUG_RE.sub("-", name.strip().lower()).strip("-")
    return slug or "workspace"


def _unique_slug(db: Session, base: str) -> str:
    slug = base
    suffix = 1
    while db.scalar(select(Tenant.id).where(Tenant.slug == slug)) is not None:
        suffix += 1
        slug = f"{base}-{suffix}"
    return slug


def _user_response(user: User, tenant: Tenant) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        tenant=TenantResponse.model_validate(tenant),
    )


def _start_session(db: Session, request: Request, response: Response, user: User) -> None:
    settings = get_settings()
    token = generate_token()
    db.add(
        SessionRecord(
            token_hash=hash_token(token),
            user_id=user.id,
            tenant_id=user.tenant_id,
            expires_at=session_expiry(),
        )
    )
    response.set_cookie(
        key=settings.session_cookie_name,
        value=sign_token(token),
        httponly=True,
        samesite="lax",
        secure=not settings.debug,
        max_age=settings.session_ttl_days * 24 * 60 * 60,
        path="/",
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    problems = validate_password_strength(payload.password)
    if problems:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "That password is too weak.", "problems": problems},
        )

    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with that email already exists.",
        )

    workspace_name = payload.workspace_name or f"{payload.name}'s workspace"
    tenant = Tenant(
        id=str(uuid.uuid4()),
        slug=_unique_slug(db, _slugify(workspace_name)),
        name=workspace_name,
    )
    db.add(tenant)
    db.flush()

    user = User(
        id=str(uuid.uuid4()),
        email=payload.email,
        password_hash=hash_password(payload.password),
        name=payload.name,
        tenant_id=tenant.id,
        role="owner",
    )
    db.add(user)
    db.flush()

    _start_session(db, request, response, user)
    record_audit(db, tenant.id, user.id, "user.register", "user", user.id)
    db.commit()

    return AuthResponse(user=_user_response(user, tenant))


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None or not verify_password(payload.password, user.password_hash):
        # The same message either way - do not reveal which emails exist.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="That email and password do not match.",
        )

    tenant = db.get(Tenant, user.tenant_id)
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This workspace is not available.",
        )

    user.last_login_at = datetime.now(UTC)
    _start_session(db, request, response, user)
    record_audit(db, tenant.id, user.id, "user.login", "user", user.id)
    db.commit()

    return AuthResponse(user=_user_response(user, tenant))


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> MessageResponse:
    settings = get_settings()
    raw = request.cookies.get(settings.session_cookie_name)
    if raw:
        recovered = unsign_token(raw)
        if recovered:
            record = db.scalar(
                select(SessionRecord).where(SessionRecord.token_hash == hash_token(recovered))
            )
            if record is not None:
                db.delete(record)

    response.delete_cookie(settings.session_cookie_name, path="/")
    db.commit()
    return MessageResponse(message="Signed out.")


@router.get("/me", response_model=UserResponse)
def me(principal: Principal = Depends(get_principal)) -> UserResponse:
    return _user_response(principal.user, principal.tenant)
