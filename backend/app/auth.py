"""Authentication and 3-tier organization RBAC for Evidentra.

Tenant identity comes from verified Clerk session JWTs:
- ``org_id``  (or Clerk v2 ``o.id``)
- ``user_id`` (``sub``)
- ``org_role`` (``org:admin`` / ``org:analyst`` / ``org:viewer``; Clerk v2 ``o.rol``)

When ``DEV_BYPASS_AUTH=true`` the middleware-less local development flow defaults
to ``org_dev_default`` / ``org:admin`` so offline demo tests keep working, while
optional ``X-Org-Id`` / ``X-User-Id`` / ``X-Dev-Role`` headers allow local role
simulation (honored only while bypass is enabled).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import Depends, HTTPException, Request, status

from app.core.config import settings

ROLE_ADMIN = "org:admin"
ROLE_ANALYST = "org:analyst"
ROLE_VIEWER = "org:viewer"

DEFAULT_ORG_ID = "org_dev_default"
DEFAULT_DEV_USER_ID = "dev_user"

_ROLE_ALIASES: dict[str, str] = {
    "org:admin": ROLE_ADMIN,
    "admin": ROLE_ADMIN,
    "org_admin": ROLE_ADMIN,
    "org:analyst": ROLE_ANALYST,
    "analyst": ROLE_ANALYST,
    "org:member": ROLE_ANALYST,
    "member": ROLE_ANALYST,
    "org:viewer": ROLE_VIEWER,
    "viewer": ROLE_VIEWER,
}

_ROLE_RANK: dict[str, int] = {
    ROLE_VIEWER: 1,
    ROLE_ANALYST: 2,
    ROLE_ADMIN: 3,
}

_JWKS_CLIENTS: dict[str, Any] = {}
_JWKS_LOCK = threading.Lock()


@dataclass(frozen=True)
class AuthContext:
    """Verified caller identity used for tenant scoping and RBAC checks."""

    user_id: str
    org_id: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def is_analyst(self) -> bool:
        return self.role in {ROLE_ADMIN, ROLE_ANALYST}

    @property
    def is_viewer(self) -> bool:
        return self.role in {ROLE_VIEWER, ROLE_ANALYST, ROLE_ADMIN}

    def has_role(self, minimum_role: str) -> bool:
        return _ROLE_RANK.get(self.role, 0) >= _ROLE_RANK.get(minimum_role, 99)


def normalize_role(role: str | None, default: str = ROLE_VIEWER) -> str:
    """Map Clerk role claim variants onto the 3 canonical Evidentra tiers."""
    if role is not None:
        key = str(role).strip().lower()
        if key in _ROLE_ALIASES:
            return _ROLE_ALIASES[key]
    return default


def _jwks_url() -> str:
    explicit = (settings.clerk_jwks_url or "").strip()
    if explicit:
        return explicit
    issuer = (settings.clerk_issuer or "").strip().rstrip("/")
    if issuer:
        return f"{issuer}/.well-known/jwks.json"
    return ""


def verify_clerk_jwt(token: str) -> dict[str, Any]:
    """Verify a Clerk RS256 session JWT against the configured JWKS endpoint."""
    try:
        import jwt
        from jwt import PyJWKClient
    except Exception as exc:  # pragma: no cover - dependency missing
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk JWT verification dependency is not installed",
        ) from exc

    jwks_url = _jwks_url()
    if not jwks_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Clerk JWKS URL or issuer is not configured",
        )

    issuer = (settings.clerk_issuer or "").strip() or None
    audience = (settings.clerk_audience or "").strip() or None
    try:
        with _JWKS_LOCK:
            client = _JWKS_CLIENTS.get(jwks_url)
            if client is None:
                client = PyJWKClient(jwks_url)
                _JWKS_CLIENTS[jwks_url] = client
        signing_key = client.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"verify_aud": bool(audience), "verify_iss": bool(issuer)},
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Clerk session token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if not isinstance(claims, dict):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Clerk session token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return claims


def parse_clerk_claims(claims: dict[str, Any]) -> AuthContext:
    """Extract ``org_id``, ``user_id`` and ``org_role`` from verified JWT claims."""
    org_id = claims.get("org_id") or claims.get("organization_id")
    org_obj = claims.get("o") or claims.get("org")
    if not org_id and isinstance(org_obj, dict):
        org_id = org_obj.get("id")

    user_id = claims.get("sub") or claims.get("user_id") or claims.get("azp")
    if not org_id or not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Clerk session token must include an active organization and subject",
            headers={"WWW-Authenticate": "Bearer"},
        )

    raw_role = claims.get("org_role") or claims.get("role")
    if not raw_role and isinstance(org_obj, dict):
        raw_role = org_obj.get("rol") or org_obj.get("role")
    role = normalize_role(raw_role, default=ROLE_VIEWER)

    return AuthContext(
        user_id=str(user_id),
        org_id=str(org_id),
        role=role,
    )


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    parts = header.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        token = parts[1].strip()
        return token or None
    return None


def get_current_user(request: Request) -> AuthContext:
    """FastAPI dependency resolving the verified caller for every request."""
    if settings.dev_bypass_auth:
        raw_org = (
            request.headers.get("x-org-id")
            or request.headers.get("x-dev-org-id")
            or request.headers.get("x-clerk-org-id")
            or ""
        ).strip()
        raw_user = (
            request.headers.get("x-user-id")
            or request.headers.get("x-dev-user-id")
            or ""
        ).strip()
        raw_role = (
            request.headers.get("x-dev-role")
            or request.headers.get("x-org-role")
            or request.headers.get("x-clerk-role")
            or ""
        ).strip()
        role = (
            normalize_role(raw_role, default=ROLE_VIEWER)
            if raw_role
            else ROLE_ADMIN
        )
        return AuthContext(
            user_id=raw_user or DEFAULT_DEV_USER_ID,
            org_id=raw_org or DEFAULT_ORG_ID,
            role=role,
        )

    token = _bearer_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Clerk bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    claims = verify_clerk_jwt(token)
    return parse_clerk_claims(claims)


def require_role(minimum_role: str) -> Callable[..., AuthContext]:
    """Build a FastAPI dependency enforcing at least ``minimum_role``."""

    async def dependency(user: AuthContext = Depends(get_current_user)) -> AuthContext:
        if not user.has_role(minimum_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Insufficient role: {minimum_role} required "
                    f"(current role: {user.role})"
                ),
            )
        return user

    return dependency


# Convenience dependencies matching the three Clerk organization tiers.
require_viewer = require_role(ROLE_VIEWER)
require_analyst = require_role(ROLE_ANALYST)
require_admin = require_role(ROLE_ADMIN)

__all__ = [
    "AuthContext",
    "DEFAULT_DEV_USER_ID",
    "DEFAULT_ORG_ID",
    "ROLE_ADMIN",
    "ROLE_ANALYST",
    "ROLE_VIEWER",
    "get_current_user",
    "normalize_role",
    "parse_clerk_claims",
    "require_admin",
    "require_analyst",
    "require_role",
    "require_viewer",
    "verify_clerk_jwt",
]
