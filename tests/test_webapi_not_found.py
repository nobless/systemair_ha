"""A 404 from the IAM ends a request at once instead of retrying it."""

# ruff: noqa: D102, PT009, PT027

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from custom_components.systemair.api import SystemairApiClientNotFoundError, SystemairWebApiClient

NOT_FOUND_PAGE = "<html><head><title>IAM - 404</title></head><body><h1>IAM</h1><h2>404 - Page not found</h2></body></html>"


class FakeResponse:
    """Minimal aiohttp response stand-in."""

    def __init__(self, body: str, status: int) -> None:
        """Store the body and status."""
        self._body = body
        self.status = status
        self.url = "http://192.0.2.1/menu"

    async def text(self) -> str:
        """Return the body."""
        return self._body


class WebApiNotFoundTest(unittest.IsolatedAsyncioTestCase):
    """Older IAM firmware answers /menu with a 404 page."""

    async def test_404_is_not_retried(self) -> None:
        session = AsyncMock()
        session.request = AsyncMock(side_effect=lambda **_: FakeResponse(NOT_FOUND_PAGE, 404))
        client = SystemairWebApiClient("192.0.2.1", session)

        with (
            patch("custom_components.systemair.api.asyncio.sleep", AsyncMock()) as sleep,
            self.assertRaises(SystemairApiClientNotFoundError),
        ):
            await client.async_get_endpoint("menu")

        self.assertEqual(session.request.await_count, 1)
        sleep.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
