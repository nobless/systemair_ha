"""Modbus polls retry once and serve cached data through short outages."""

# ruff: noqa: PT009, SLF001

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.systemair.api import ModbusConnectionError
from custom_components.systemair.coordinator import TRANSIENT_FAILURE_THRESHOLD, SystemairDataUpdateCoordinator

CACHED = {"1160": 2}
FRESH = {"1160": 3}


def _coordinator(get_all_data: AsyncMock, data: dict | None = CACHED) -> SystemairDataUpdateCoordinator:
    coordinator = SystemairDataUpdateCoordinator.__new__(SystemairDataUpdateCoordinator)
    coordinator.client = SimpleNamespace(get_all_data=get_all_data)
    coordinator.config_entry = SimpleNamespace(options={})
    coordinator._is_webapi = False
    coordinator._is_homesolution = False
    coordinator.modbus_parameters = []
    coordinator.data = data
    return coordinator


def _error() -> ModbusConnectionError:
    return ModbusConnectionError("Failed to read any data blocks from the device.")


@patch("custom_components.systemair.coordinator.asyncio.sleep", new_callable=AsyncMock)
class ModbusPollToleranceTest(unittest.IsolatedAsyncioTestCase):
    """Verify the Modbus retry and stale-value tolerance."""

    async def test_single_glitch_is_absorbed_by_retry(self, sleep: AsyncMock) -> None:
        """A failed read followed by a good one returns fresh data and resets the counter."""
        read = AsyncMock(side_effect=[_error(), FRESH])
        coordinator = _coordinator(read)
        coordinator._transient_failures = 2

        self.assertEqual(await coordinator._async_update_data(), FRESH)
        self.assertEqual(read.await_count, 2)
        sleep.assert_awaited_once()
        self.assertEqual(coordinator._transient_failures, 0)

    async def test_cached_data_until_threshold_then_update_failed(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        """Failed polls keep the last values up to the threshold, then fail the update."""
        coordinator = _coordinator(AsyncMock(side_effect=_error()))
        coordinator._transient_failures = 0

        for _ in range(TRANSIENT_FAILURE_THRESHOLD):
            self.assertEqual(await coordinator._async_update_data(), CACHED)
        with self.assertRaises(UpdateFailed):  # noqa: PT027
            await coordinator._async_update_data()

    async def test_first_refresh_fails_fast_without_retry(self, sleep: AsyncMock) -> None:
        """With no cached data, the first failure raises at once so setup can retry."""
        read = AsyncMock(side_effect=_error())
        coordinator = _coordinator(read, data=None)
        coordinator._transient_failures = 0

        with self.assertRaises(UpdateFailed):  # noqa: PT027
            await coordinator._async_update_data()
        self.assertEqual(read.await_count, 1)
        sleep.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
