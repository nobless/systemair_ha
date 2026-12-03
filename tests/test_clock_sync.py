"""The clock sync button writes HR 6001-6006 in one request; DST is a switch."""

# ruff: noqa: PT009, SLF001

from __future__ import annotations

import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.systemair import button as button_module
from custom_components.systemair import switch as switch_module
from custom_components.systemair.api import SystemairClientBase, SystemairModbusClient
from custom_components.systemair.coordinator import SystemairDataUpdateCoordinator
from custom_components.systemair.modbus import parameter_map
from custom_components.systemair.profiles.save import SAVE_READ_BLOCKS_BASE

CLOCK_START = 6001
LOCAL_TIME = datetime(2026, 12, 3, 1, 2, 3)  # noqa: DTZ001
CLOCK_VALUES = [2026, 12, 3, 1, 2, 3]


def _coordinator() -> SystemairDataUpdateCoordinator:
    coordinator = SystemairDataUpdateCoordinator.__new__(SystemairDataUpdateCoordinator)
    coordinator.client = SimpleNamespace(write_registers=AsyncMock())
    coordinator.config_entry = SimpleNamespace(options={})
    coordinator._is_webapi = False
    coordinator._is_homesolution = False
    coordinator.modbus_parameters = []
    coordinator.data = {}
    coordinator.async_update_listeners = MagicMock()  # type: ignore[method-assign]
    coordinator.async_refresh_after_write = AsyncMock()  # type: ignore[method-assign]
    return coordinator


class ClockSyncTest(unittest.IsolatedAsyncioTestCase):
    """Clock registers, button and DST switch."""

    def test_clock_registers_are_polled(self) -> None:
        """HR 6001-6007 fall inside a SAVE read block."""
        for address in range(CLOCK_START, 6008):
            with self.subTest(address=address):
                self.assertTrue(any(start <= address < start + count for start, count in SAVE_READ_BLOCKS_BASE))

    def test_clock_register_values(self) -> None:
        """Year, month, day, hour, minute and second, in register order."""
        self.assertEqual(button_module.clock_register_values(LOCAL_TIME), CLOCK_VALUES)

    async def test_button_writes_local_time_in_one_request(self) -> None:
        """Pressing the button writes all six registers starting at HR 6001."""
        coordinator = _coordinator()
        description = next(d for d in button_module.ENTITY_DESCRIPTIONS if d.key == "sync_clock")
        entity = button_module.SystemairButton.__new__(button_module.SystemairButton)
        entity.coordinator = coordinator
        entity.entity_description = description
        with patch.object(button_module.dt_util, "now", return_value=LOCAL_TIME):
            await entity.async_press()
        coordinator.client.write_registers.assert_awaited_once_with(CLOCK_START, CLOCK_VALUES)
        self.assertEqual(coordinator.data[str(CLOCK_START - 1)], CLOCK_VALUES[0])
        self.assertEqual(coordinator.data[str(CLOCK_START + 4)], CLOCK_VALUES[5])

    async def test_modbus_client_uses_one_multi_register_write(self) -> None:
        """Modbus TCP sends one multi-register write."""
        client = SystemairModbusClient(MagicMock(), host="127.0.0.1", port=502, slave_id=1)
        client._unit = MagicMock(connected=True, write_registers=AsyncMock())
        await client.write_registers(CLOCK_START, CLOCK_VALUES)
        client._unit.write_registers.assert_awaited_once_with(address=CLOCK_START - 1, values=CLOCK_VALUES)

    async def test_base_client_falls_back_to_single_writes(self) -> None:
        """Clients without a multi-register write send one request per register."""
        client = MagicMock(spec=SystemairClientBase)
        client.write_register = AsyncMock()
        await SystemairClientBase.write_registers(client, CLOCK_START, [1, 2])
        self.assertEqual(client.write_register.await_args_list[0].args, (CLOCK_START, 1))
        self.assertEqual(client.write_register.await_args_list[1].args, (CLOCK_START + 1, 2))

    def test_dst_switch_uses_auto_summer_winter_register(self) -> None:
        """The DST switch maps to HR 6007."""
        description = next(d for d in switch_module.ENTITY_DESCRIPTIONS if d.key == "daylight_saving_time")
        self.assertEqual(description.registry, parameter_map["REG_TIME_AUTO_SUM_WIN"])
        self.assertTrue(description.registry.boolean)


if __name__ == "__main__":
    unittest.main()
