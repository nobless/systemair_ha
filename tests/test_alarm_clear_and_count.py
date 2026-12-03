"""Clear all alarms (HR 15905) and the active alarm count (IR 15906)."""

# ruff: noqa: PT009, SLF001

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from custom_components.systemair import button as button_module
from custom_components.systemair import sensor as sensor_module
from custom_components.systemair.coordinator import SystemairDataUpdateCoordinator
from custom_components.systemair.modbus import parameter_map
from custom_components.systemair.profiles.save import SAVE_READ_BLOCKS_BASE

CLEAR_ALL = 15905
AMOUNT_ACTIVE = 15906


def _coordinator() -> SystemairDataUpdateCoordinator:
    coordinator = SystemairDataUpdateCoordinator.__new__(SystemairDataUpdateCoordinator)
    coordinator.client = SimpleNamespace(write_register=AsyncMock())
    coordinator.config_entry = SimpleNamespace(options={})
    coordinator._is_webapi = False
    coordinator._is_homesolution = False
    coordinator.modbus_parameters = []
    coordinator.data = {}
    coordinator.async_update_listeners = MagicMock()  # type: ignore[method-assign]
    coordinator.async_refresh_after_write = AsyncMock()  # type: ignore[method-assign]
    return coordinator


class AlarmClearAndCountTest(unittest.IsolatedAsyncioTestCase):
    """The alarm button and count sensor use the documented registers."""

    def test_registers_are_polled(self) -> None:
        """Both registers fall inside the SAVE alarm status block."""
        for address in (CLEAR_ALL, AMOUNT_ACTIVE):
            with self.subTest(address=address):
                self.assertTrue(any(start <= address < start + count for start, count in SAVE_READ_BLOCKS_BASE))

    async def test_clear_button_writes_one(self) -> None:
        """Pressing Clear alarms writes 1 to HR 15905."""
        coordinator = _coordinator()
        description = next(d for d in button_module.ENTITY_DESCRIPTIONS if d.key == "clear_alarms")
        self.assertFalse(description.writes_32bit)
        entity = button_module.SystemairButton.__new__(button_module.SystemairButton)
        entity.coordinator = coordinator
        entity.entity_description = description
        await entity.async_press()
        coordinator.client.write_register.assert_awaited_once_with(CLEAR_ALL, 1)

    def test_active_alarm_count_sensor(self) -> None:
        """The count sensor reads IR 15906 as a plain number."""
        description = next(d for d in sensor_module.ENTITY_DESCRIPTIONS if d.key == "active_alarms")
        self.assertEqual(description.registry, parameter_map["REG_ALARM_AMOUNT_ACTIVE"])
        coordinator = _coordinator()
        coordinator.data = {str(AMOUNT_ACTIVE - 1): 2}
        self.assertEqual(coordinator.get_modbus_data(description.registry), 2)


if __name__ == "__main__":
    unittest.main()
