"""JWT-based multi-tenant authentication for Vela.

Provides token issuance, verification, and a FastAPI dependency that
injects the current tenant ID into every protected route.
"""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import yaml
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, Field

from vela.logger import get_logger


logger = get_logger("auth")

_bearer_scheme = HTTPBearer(auto_error=False)
_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

_DEFAULT_ALGORITHM = "HS256"
_DEFAULT_TOKEN_EXPIRE_MINUTES = 60


class TokenRequest(BaseModel):
    """Request body for POST /auth/token."""

    username: str = Field(..., description="Username")
    password: str = Field(..., description="Password")


class TokenResponse(BaseModel):
    """Response body for POST /auth/token."""

    access_token: str
    token_type: str = "bearer"
    tenant_id: str
    expires_in: int


class UserRecord(BaseModel):
    """A single user entry loaded from users.yaml."""

    username: str
    password_hash: str
    tenant_id: str
    roles: List[str] = Field(default_factory=lambda: ["user"])


class TenantContext(BaseModel):
    """Injected into routes via get_current_tenant dependency."""

    tenant_id: str
    username: str
    roles: List[str]


def _get_secret_key() -> str:
    """Read the JWT secret from environment.

    When ``VELA_AUTH_ENABLED=1`` and no secret is configured, this function
    raises ``RuntimeError`` to prevent running with a publicly-known secret.
    In development mode (auth disabled), it falls back to a deterministic key.
    """
    key = os.getenv("VELA_JWT_SECRET", "").strip()
    if not key:
        if _is_auth_enabled():
            raise RuntimeError(
                "VELA_JWT_SECRET must be set when authentication is enabled. "
                "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
            )
        logger.warning(
            "VELA_JWT_SECRET not set — using insecure default. "
            "Set VELA_JWT_SECRET before enabling authentication."
        )
        key = "vela-dev-secret-do-not-use-in-production"
    return key


def _get_token_expiry_minutes() -> int:
    """Read token expiry from environment."""
    raw = os.getenv("VELA_TOKEN_EXPIRE_MINUTES", "").strip()
    if raw and raw.isdigit():
        return int(raw)
    return _DEFAULT_TOKEN_EXPIRE_MINUTES


def load_users(users_path: Optional[str] = None) -> Dict[str, UserRecord]:
    """Load user records from a YAML file.

    Args:
        users_path: Path to users.yaml. Falls back to VELA_USERS_FILE env var,
                    then configs/users.yaml.

    Returns:
        Dict mapping username → UserRecord.
    """
    if users_path is None:
        users_path = os.getenv("VELA_USERS_FILE", "configs/users.yaml")

    path = Path(users_path)
    if not path.exists():
        logger.warning(f"Users file not found at {path} — auth will reject all logins")
        return {}

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    users: Dict[str, UserRecord] = {}
    for entry in data.get("users", []):
        record = UserRecord(
            username=entry["username"],
            password_hash=entry["password_hash"],
            tenant_id=entry["tenant_id"],
            roles=entry.get("roles", ["user"]),
        )
        users[record.username] = record

    logger.info(f"Loaded {len(users)} user(s) from {path}")
    return users


def hash_password(plain: str) -> str:
    """Hash a plaintext password for storage in users.yaml."""
    return _pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    return _pwd_context.verify(plain, hashed)


def create_access_token(
    username: str,
    tenant_id: str,
    roles: List[str],
    expires_minutes: Optional[int] = None,
) -> str:
    """Create a signed JWT access token.

    Args:
        username: The authenticated username.
        tenant_id: The user's tenant ID.
        roles: The user's roles.
        expires_minutes: Override for token lifetime.

    Returns:
        Encoded JWT string.
    """
    if expires_minutes is None:
        expires_minutes = _get_token_expiry_minutes()

    expire = datetime.now(timezone.utc) + timedelta(minutes=expires_minutes)
    payload = {
        "sub": username,
        "tenant_id": tenant_id,
        "roles": roles,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, _get_secret_key(), algorithm=_DEFAULT_ALGORITHM)


def decode_token(token: str) -> Dict[str, object]:
    """Decode and validate a JWT token.

    Raises:
        HTTPException: If the token is invalid or expired.
    """
    try:
        payload = jwt.decode(token, _get_secret_key(), algorithms=[_DEFAULT_ALGORITHM])
        return payload
    except JWTError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {e}",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _is_auth_enabled() -> bool:
    """Check if authentication is enabled via environment."""
    raw = os.getenv("VELA_AUTH_ENABLED", "").strip().lower()
    # Auth is disabled by default for backward compatibility.
    # Set VELA_AUTH_ENABLED=1 to require JWT on all routes.
    return raw in {"1", "true", "yes", "on"}


def warn_if_auth_disabled() -> None:
    """Log a startup warning when authentication is not enabled."""
    if not _is_auth_enabled():
        logger.warning(
            "⚠ Authentication is DISABLED — all endpoints are publicly accessible. "
            "Set VELA_AUTH_ENABLED=1 and VELA_JWT_SECRET to secure the API."
        )


async def get_current_tenant(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> Optional[TenantContext]:
    """FastAPI dependency: extract and validate the tenant from the JWT.

    When auth is disabled (default), returns None so existing routes
    continue to work without breaking changes.
    """
    if not _is_auth_enabled():
        return None

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_token(credentials.credentials)
    username = payload.get("sub")
    tenant_id = payload.get("tenant_id")
    roles = payload.get("roles", ["user"])

    if not username or not tenant_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing required claims",
        )

    return TenantContext(
        tenant_id=str(tenant_id),
        username=str(username),
        roles=list(roles) if isinstance(roles, list) else [str(roles)],
    )


def namespace_doc_id(doc_id: str, tenant: Optional[TenantContext]) -> str:
    """Prefix a document ID with the tenant namespace.

    Args:
        doc_id: The base document ID.
        tenant: The current tenant context, or None if auth is disabled.

    Returns:
        Namespaced ID like 'tenant_id::doc_id', or the original ID if no tenant.
    """
    if tenant is None:
        return doc_id
    return f"{tenant.tenant_id}::{doc_id}"


def _sanitize_yql_value(value: str) -> str:
    """Sanitize a value for safe interpolation into YQL strings.

    Removes characters that could break out of a YQL string literal.
    """
    # Strip quotes, backslashes, and control characters
    return "".join(c for c in value if c.isalnum() or c in "-_. ")


def tenant_filter_yql(tenant: Optional[TenantContext]) -> str:
    """Return a YQL filter clause for the current tenant.

    The tenant_id is sanitized to prevent YQL injection attacks.

    Returns:
        A YQL AND clause like ' AND tenant_id contains "t1"', or empty string.
    """
    if tenant is None:
        return ""
    safe_id = _sanitize_yql_value(tenant.tenant_id)
    return f' AND tenant_id contains "{safe_id}"'
