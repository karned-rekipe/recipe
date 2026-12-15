from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest

from adapters.input.fastmcp.dependencies import (
    _logical_tenant_context,
    _pin_session,
    inject_tenant_uri,
)
from domain.models.tenant_context import TenantContext

TENANT_A = "fc880718-cfc4-57e4-b7c5-2ceaad4199af"
TENANT_B = "3d69df0c-52c0-5ef5-aed7-aebc9773da9f"
MEMBERSHIP_A = "8ec10692-f31b-5aba-9771-1b9da653c33e"
MEMBERSHIP_B = "e212d9b8-d4d6-5ec0-b293-d589e18b313a"


def _claims() -> dict:
    return {
        "sub": "user-1",
        "scope": "recipes:read recipes:write",
        "rekipe_tenants": {
            "schema_version": 1,
            "memberships": [
                {
                    "tenant_id": TENANT_A,
                    "membership_id": MEMBERSHIP_A,
                    "roles": ["member"],
                    "version": 1,
                },
                {
                    "tenant_id": TENANT_B,
                    "membership_id": MEMBERSHIP_B,
                    "roles": ["guest"],
                    "version": 1,
                },
            ],
        },
    }


def _context() -> SimpleNamespace:
    return SimpleNamespace()


async def test_mcp_requires_a_request_context() -> None:
    with pytest.raises(PermissionError, match="authentication_required"):
        await inject_tenant_uri(None)


async def test_mcp_selects_only_a_membership_proven_by_the_token() -> None:
    ctx = _context()
    with (
        patch(
            "adapters.input.fastmcp.dependencies._extract_headers",
            return_value={"x-rekipe-tenant-id": TENANT_A},
        ),
        patch(
            "adapters.input.fastmcp.dependencies.get_access_token",
            return_value=SimpleNamespace(claims=_claims()),
        ),
        patch(
            "adapters.input.fastmcp.dependencies._pin_session",
            new=AsyncMock(),
        ),
    ):
        context = await _logical_tenant_context(ctx)  # type: ignore[arg-type]

    assert context.tenant_id == UUID(TENANT_A)
    assert context.membership_id == UUID(MEMBERSHIP_A)
    assert context.roles == frozenset({"member"})


async def test_mcp_refuses_header_tenant_outside_memberships() -> None:
    ctx = _context()
    with (
        patch(
            "adapters.input.fastmcp.dependencies._extract_headers",
            return_value={"x-rekipe-tenant-id": "5f53ceea-a943-524a-921b-c2e66544d1fb"},
        ),
        patch(
            "adapters.input.fastmcp.dependencies.get_access_token",
            return_value=SimpleNamespace(claims=_claims()),
        ),
    ):
        with pytest.raises(PermissionError, match="403: invalid_tenant"):
            await _logical_tenant_context(ctx)  # type: ignore[arg-type]


async def test_mcp_multi_tenant_user_must_select_an_active_tenant() -> None:
    ctx = _context()
    with (
        patch("adapters.input.fastmcp.dependencies._extract_headers", return_value={}),
        patch(
            "adapters.input.fastmcp.dependencies.get_access_token",
            return_value=SimpleNamespace(claims=_claims()),
        ),
    ):
        with pytest.raises(PermissionError, match="400: missing_active_tenant"):
            await _logical_tenant_context(ctx)  # type: ignore[arg-type]


async def test_mcp_session_cannot_switch_tenant_or_user() -> None:
    context = TenantContext(
        user_id="user-1",
        tenant_id=UUID(TENANT_A),
        membership_id=UUID(MEMBERSHIP_A),
        roles=frozenset({"member"}),
        request_id="request-1",
    )
    ctx = SimpleNamespace(
        get_state=AsyncMock(
            return_value={
                "user_id": "user-1",
                "tenant_id": TENANT_B,
                "membership_id": MEMBERSHIP_B,
            }
        ),
        set_state=AsyncMock(),
    )

    with pytest.raises(PermissionError, match="cross_tenant_session_forbidden"):
        await _pin_session(ctx, context)  # type: ignore[arg-type]


async def test_mcp_resolves_storage_after_logical_validation() -> None:
    logical = TenantContext(
        user_id="user-1",
        tenant_id=UUID(TENANT_A),
        membership_id=UUID(MEMBERSHIP_A),
        roles=frozenset({"member"}),
        request_id="request-1",
    )
    resolved = SimpleNamespace(get=lambda _name: None)
    resolver = SimpleNamespace(resolve=AsyncMock(return_value=resolved))
    with (
        patch(
            "adapters.input.fastmcp.dependencies._logical_tenant_context",
            new=AsyncMock(return_value=logical),
        ),
        patch(
            "adapters.input.fastmcp.dependencies._get_header_tenant_resolver",
            return_value=resolver,
        ),
        patch("arclith.adapters.context.set_tenant_context") as set_storage,
        patch("adapters.input.fastmcp.dependencies.set_current_tenant_context"),
    ):
        returned = await inject_tenant_uri(_context())  # type: ignore[arg-type]

    assert returned == logical
    resolver.resolve.assert_awaited_once_with(TENANT_A)
    set_storage.assert_called_once_with(resolved)
