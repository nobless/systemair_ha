"""WebAPI polling covers every register entities read, including raw alarm-log addresses."""

# ruff: noqa: PT009, SLF001

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

from custom_components.systemair.coordinator import SystemairDataUpdateCoordinator
from custom_components.systemair.modbus import parameter_map


class FakeWebApiClient:
    """Record which WebAPI read path the coordinator used."""

    def __init__(self) -> None:
        """Initialize call log."""
        self.calls: list[tuple[str, Any]] = []

    async def get_all_data(self, **kwargs: bool) -> dict[str, int]:
        """Return a full block read."""
        self.calls.append(("get_all_data", kwargs))
        return {"15700": 7}

    async def async_get_data(self, params: list[Any]) -> dict[str, int]:
        """Return values for the requested registers."""
        self.calls.append(("async_get_data", [param.register for param in params]))
        return {str(param.register - 1): 1 for param in params}


def _coordinator(client: FakeWebApiClient) -> SystemairDataUpdateCoordinator:
    coordinator = SystemairDataUpdateCoordinator.__new__(SystemairDataUpdateCoordinator)
    coordinator.client = client
    coordinator.config_entry = SimpleNamespace(options={})
    coordinator._is_webapi = True
    coordinator._is_homesolution = False
    coordinator.modbus_parameters = []
    coordinator.data = None
    return coordinator


class WebApiPollingTest(unittest.IsolatedAsyncioTestCase):
    """Verify the WebAPI coordinator reads what entities need."""

    async def test_first_refresh_reads_all_blocks_even_with_registered_parameters(self) -> None:
        """Registering climate registers before the first refresh must not limit it to them."""
        client = FakeWebApiClient()
        coordinator = _coordinator(client)
        coordinator.register_modbus_parameters(parameter_map["REG_FUNCTION_ACTIVE_HEATER"])

        await coordinator._async_update_data()

        self.assertEqual(client.calls[0][0], "get_all_data")

    async def test_raw_register_reads_are_polled_after_first_refresh(self) -> None:
        """Alarm-history raw addresses must be included in later targeted polls."""
        client = FakeWebApiClient()
        coordinator = _coordinator(client)
        coordinator.data = await coordinator._async_update_data()

        self.assertEqual(coordinator.get_raw_register(15701), 7)
        await coordinator._async_update_data()

        self.assertEqual(client.calls[-1][0], "async_get_data")
        self.assertIn(15701, client.calls[-1][1])
