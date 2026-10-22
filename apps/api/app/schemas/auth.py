"""Authentication API schemas."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(value: str) -> str:
    normalised = value.strip().lower()
    if not _EMAIL_RE.match(normalised):
        raise ValueError("That does not look like an email address.")
    return normalised


class RegisterRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    workspace_name: str | None = Field(default=None, max_length=200)

    _email = field_validator("email")(_validate_email)


class LoginRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=200)

    _email = field_validator("email")(_validate_email)


class TenantResponse(BaseModel):
    id: str
    slug: str
    name: str
    plan: str = "free"

    model_config = ConfigDict(from_attributes=True)


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str = "owner"
    tenant: TenantResponse

    model_config = ConfigDict(from_attributes=True)


class AuthResponse(BaseModel):
    user: UserResponse


class MessageResponse(BaseModel):
    message: str
