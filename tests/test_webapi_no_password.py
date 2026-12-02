"""WebAPI units without a password must never be pushed into reauth."""

# ruff: noqa: PT009, PT027, SLF001

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from custom_components.systemair.api import (
    SystemairApiClientCommunicationError,
    SystemairAuthError,
    SystemairWebApiClient,
)


class FakeResponse:
    """Minimal aiohttp response stand-in."""

    def __init__(self, body: str) -> None:
        """Store the body."""
        self._body = body

    async def text(self) -> str:
        """Return the body."""
        return self._body


class WebApiNoPasswordTest(unittest.IsolatedAsyncioTestCase):
    """ERROR from passwordless firmware is a communication error, not an auth failure."""

    async def test_error_body_without_password_is_not_auth_failure(self) -> None:
        """Repeated ERROR bodies end as a communication error."""
        session = AsyncMock()
        session.request = AsyncMock(side_effect=lambda **_: FakeResponse("ERROR"))
        client = SystemairWebApiClient("192.0.2.1", session, defer_auth_errors=False)

        with (
            patch("custom_components.systemair.api.asyncio.sleep", AsyncMock()),
            self.assertRaises(SystemairApiClientCommunicationError) as ctx,
        ):
            await client._api_wrapper(method="get", url="http://192.0.2.1/mread?{}", expects_data=True)

        self.assertNotIsInstance(ctx.exception, SystemairAuthError)
        self.assertEqual(client._consecutive_auth_failures, 0)
