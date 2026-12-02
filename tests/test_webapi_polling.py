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
        self.last_read_error: Exception | None = None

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


class WebApiTransientFailureTest(unittest.IsolatedAsyncioTestCase):
    """Short WebAPI outages keep cached data; long ones fail the update."""

    async def test_cached_data_until_threshold_then_update_failed(self) -> None:
        """Three failed polls serve the last data, the fourth raises UpdateFailed."""
        from homeassistant.helpers.update_coordinator import UpdateFailed  # noqa: PLC0415

        from custom_components.systemair.api import ModbusConnectionError  # noqa: PLC0415
        from custom_components.systemair.coordinator import TRANSIENT_FAILURE_THRESHOLD  # noqa: PLC0415

        client = FakeWebApiClient()
        coordinator = _coordinator(client)
        coordinator.data = {"1": 5}
        coordinator.modbus_parameters = [parameter_map["REG_FUNCTION_ACTIVE_HEATER"]]

        async def fail(_params: list[Any]) -> dict[str, int]:
            msg = "MB DISCONNECTED"
            raise ModbusConnectionError(msg)

        client.async_get_data = fail  # type: ignore[method-assign]
        for _ in range(TRANSIENT_FAILURE_THRESHOLD):
            self.assertEqual(await coordinator._async_update_data(), {"1": 5})
        with self.assertRaises(UpdateFailed):  # noqa: PT027
            await coordinator._async_update_data()

    async def test_partial_read_merges_and_counts_failure(self) -> None:
        """A partial read merges new values over cached ones and counts as a failure."""
        client = FakeWebApiClient()
        client.last_read_error = RuntimeError("chunk failed")
        coordinator = _coordinator(client)
        coordinator.data = {"1": 5, "999": 9}
        coordinator.modbus_parameters = [parameter_map["REG_FUNCTION_ACTIVE_HEATER"]]

        data = await coordinator._async_update_data()

        self.assertEqual(data["999"], 9)
        self.assertEqual(coordinator._transient_failures, 1)


class OptimisticWriteTest(unittest.IsolatedAsyncioTestCase):
    """An accepted write shows up before the next poll."""

    async def test_written_value_is_visible_immediately(self) -> None:
        """The raw written value lands in coordinator data and listeners are notified."""
        from unittest.mock import AsyncMock, MagicMock  # noqa: PLC0415

        client = FakeWebApiClient()
        client.write_register = AsyncMock()  # type: ignore[attr-defined]
        coordinator = _coordinator(client)
        coordinator.data = {"1": 5}
        coordinator.async_update_listeners = MagicMock()  # type: ignore[method-assign]
        coordinator.async_refresh_after_write = AsyncMock()  # type: ignore[method-assign]
        register = parameter_map["REG_TC_SP"]

        await coordinator.set_modbus_data(register, 21.5)

        self.assertEqual(coordinator.data[str(register.register - 1)], 215)
        self.assertEqual(coordinator.get_modbus_data(register), 21.5)
        coordinator.async_update_listeners.assert_called_once()
