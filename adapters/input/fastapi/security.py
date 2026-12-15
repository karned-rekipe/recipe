"""Fail-closed runtime policy shared by the Recipe HTTP entry points."""

from __future__ import annotations

from ipaddress import ip_address
import os

from fastapi import HTTPException, Request, status

_TRUE_VALUES = {"1", "true", "yes", "on"}


def auth_bypass_enabled() -> bool:
    """Return whether the explicit local authentication bypass is enabled."""

    return os.getenv("REKIPE_AUTH_DISABLED", "").strip().lower() in _TRUE_VALUES


def validate_security_mode() -> None:
    """Refuse the authentication bypass outside the explicit local environment."""

    if (
        auth_bypass_enabled()
        and os.getenv("REKIPE_ENVIRONMENT", "").strip().lower() != "local"
    ):
        raise RuntimeError(
            "REKIPE_AUTH_DISABLED est réservé à REKIPE_ENVIRONMENT=local"
        )


def api_documentation_kwargs(bind_host: str) -> dict[str, None]:
    """Expose API documentation only on an explicitly local loopback listener."""

    environment = os.getenv("REKIPE_ENVIRONMENT", "").strip().lower()
    if environment == "local" and _is_loopback_host(bind_host):
        return {}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


def enforce_local_bypass_request(request: Request) -> None:
    """Keep the explicit development bypass unreachable from non-loopback clients."""

    validate_security_mode()
    host = request.client.host if request.client is not None else ""
    if not _is_loopback_host(host):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "auth_bypass_remote_forbidden",
                "message": "Le bypass d'authentification local est limité au loopback",
            },
        )


def _is_loopback_host(host: str) -> bool:
    if host.strip().lower() == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False
