"""Tests for Modbus error handling on a unit of Home Assistant's shared connection."""

# ruff: noqa: D102, PT009, PT027, SLF001

from __future__ import annotations

import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.exceptions import HomeAssistantError
from modbus_connection import (
    IllegalDataAddressError,
    ModbusTimeoutError,
    ServerDeviceBusyError,
)
from modbus_connection import ModbusConnectionError as LinkConnectionError

from custom_components.systemair.api import (
    ModbusConnectFailedError,
    ModbusConnectionError,
    ModbusNoResponseError,
    SystemairModbusClient,
    SystemairSerialClient,
)


def _unit(*, connected: bool = True, read: object = None) -> MagicMock:
    unit = MagicMock(connected=connected)
    unit.read_holding_registers = read if read is not None else AsyncMock(return_value=[1])
    return unit


def _client(unit: MagicMock, *, blocks: tuple[tuple[int, int], ...] = ((1001, 2),)) -> SystemairModbusClient:
    client = SystemairModbusClient(MagicMock(), host="127.0.0.1", port=502, slave_id=1, read_blocks=blocks, alarm_detail_blocks=())
    client._unit = unit
    return client


@patch("custom_components.systemair.api.asyncio.sleep", new_callable=AsyncMock)
class ModbusRecoveryTest(unittest.IsolatedAsyncioTestCase):
    """Transient errors are retried, permanent ones surface quickly."""

    async def test_dropped_link_is_retried(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        """A link that drops mid-request reopens on the next attempt."""
        unit = _unit(read=AsyncMock(side_effect=[LinkConnectionError("reset"), [230]]))
        self.assertEqual(await _client(unit).read_registers(2001), [230])
        self.assertEqual(unit.read_holding_registers.await_count, 2)

    async def test_busy_device_is_retried(self, sleep: AsyncMock) -> None:
        """A busy reply backs off and tries again."""
        unit = _unit(read=AsyncMock(side_effect=[ServerDeviceBusyError(), ServerDeviceBusyError(), [7]]))
        self.assertEqual(await _client(unit).read_registers(2001), [7])
        self.assertEqual(sleep.await_count, 2)

    async def test_exception_reply_is_not_retried(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        """An illegal address won't change on a retry."""
        unit = _unit(read=AsyncMock(side_effect=IllegalDataAddressError()))
        with self.assertRaises(ModbusConnectionError):
            await _client(unit).read_registers(2001)
        self.assertEqual(unit.read_holding_registers.await_count, 1)

    async def test_silent_unit_stops_after_two_timeouts(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        """Each timeout holds the shared bus, so a silent unit is given up on quickly."""
        unit = _unit(read=AsyncMock(side_effect=ModbusTimeoutError("timeout")))
        with self.assertRaises(ModbusNoResponseError):
            await _client(unit).read_registers(2001)
        self.assertEqual(unit.read_holding_registers.await_count, 2)

    async def test_unreachable_unit_fails_without_retry(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        """A link that can't be opened at all is not retried."""
        unit = _unit(connected=False, read=AsyncMock(side_effect=LinkConnectionError("could not connect")))
        with self.assertRaises(ModbusConnectFailedError):
            await _client(unit).read_registers(2001)
        self.assertEqual(unit.read_holding_registers.await_count, 1)

    async def test_not_started(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        """Requests before start() fail clearly."""
        client = SystemairModbusClient(MagicMock(), host="127.0.0.1", port=502, slave_id=1)
        with self.assertRaises(ModbusConnectionError):
            await client.read_registers(2001)


@patch("custom_components.systemair.api.asyncio.sleep", new_callable=AsyncMock)
class GetAllDataTest(unittest.IsolatedAsyncioTestCase):
    """A poll keeps what it can read and stops early when nothing answers."""

    async def test_registers_are_keyed_zero_based(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        unit = _unit(read=AsyncMock(return_value=[5, 6]))
        self.assertEqual(await _client(unit).get_all_data(), {"1000": 5, "1001": 6})

    async def test_stops_after_first_connect_failure(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        unit = _unit(connected=False, read=AsyncMock(side_effect=LinkConnectionError("could not connect")))
        with self.assertRaises(ModbusConnectionError):
            await _client(unit, blocks=((1001, 2), (2001, 2), (3001, 2))).get_all_data()
        self.assertEqual(unit.read_holding_registers.await_count, 1)

    async def test_stops_when_first_block_gets_no_response(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        unit = _unit(read=AsyncMock(side_effect=ModbusTimeoutError("timeout")))
        with self.assertRaises(ModbusConnectionError):
            await _client(unit, blocks=((1001, 2), (2001, 2), (3001, 2))).get_all_data()
        self.assertEqual(unit.read_holding_registers.await_count, 2)

    async def test_one_failed_block_keeps_the_others(self, _sleep: AsyncMock) -> None:  # noqa: PT019
        unit = _unit(read=AsyncMock(side_effect=[[5, 6], IllegalDataAddressError(), [7, 8]]))
        data = await _client(unit, blocks=((1001, 2), (2001, 2), (3001, 2))).get_all_data()
        self.assertEqual(data, {"1000": 5, "1001": 6, "3000": 7, "3001": 8})


class UnitHoldTest(unittest.IsolatedAsyncioTestCase):
    """Units come from Home Assistant's modbus integration."""

    async def test_entry_holds_unit_until_unload(self) -> None:
        unit = _unit()
        entry = MagicMock()
        client = SystemairModbusClient(MagicMock(), host="127.0.0.1", port=502, slave_id=4, entry=entry)
        with patch("custom_components.systemair.api.async_get_unit", return_value=unit) as get_unit:
            await client.start()
        get_unit.assert_called_once_with(client.hass, entry, client.params, 4)
        unit.require_timeout.assert_called_once_with(5)
        await client.stop()
        self.assertIsNone(client._unit)

    async def test_config_flow_holds_temporary_unit(self) -> None:
        unit = _unit()
        released = []

        @asynccontextmanager
        async def temporary(_hass: object, _params: object, _unit_id: int):  # noqa: ANN202
            yield unit
            released.append(True)

        client = SystemairSerialClient(MagicMock(), port="/dev/ttyUSB0")
        with patch("custom_components.systemair.api.async_get_temporary_unit", temporary):
            self.assertTrue(await client.test_connection())
        self.assertEqual(released, [True])
        unit.require_timeout.assert_called_once_with(10)

    async def test_failed_test_connection_returns_false(self) -> None:
        unit = _unit(read=AsyncMock(side_effect=ModbusTimeoutError("timeout")))

        @asynccontextmanager
        async def temporary(_hass: object, _params: object, _unit_id: int):  # noqa: ANN202
            yield unit

        client = SystemairSerialClient(MagicMock(), port="/dev/ttyUSB0")
        with (
            patch("custom_components.systemair.api.async_get_temporary_unit", temporary),
            patch("custom_components.systemair.api.asyncio.sleep", new_callable=AsyncMock),
        ):
            self.assertFalse(await client.test_connection())

    async def test_device_in_use_with_other_settings(self) -> None:
        client = SystemairModbusClient(MagicMock(), host="127.0.0.1", port=502, slave_id=1, entry=MagicMock())
        with (
            patch("custom_components.systemair.api.async_get_unit", side_effect=HomeAssistantError("device_in_use")),
            self.assertRaises(ModbusConnectionError),
        ):
            await client.start()
