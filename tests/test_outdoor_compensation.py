"""Outdoor fan compensation settings are signed °C x 10 registers."""

# ruff: noqa: PT009, SLF001

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from custom_components.systemair import number as number_module
from custom_components.systemair.coordinator import SystemairDataUpdateCoordinator
from custom_components.systemair.modbus import IntegerType, parameter_map

WINTER_REGISTERS = ("REG_FAN_OUTDOOR_COMP_START_T_WINTER", "REG_FAN_OUTDOOR_COMP_STOP_T_WINTER")
SUMMER_REGISTERS = ("REG_FAN_OUTDOOR_COMP_START_T_SUMMER", "REG_FAN_OUTDOOR_COMP_STOP_T_SUMMER")
MINUS_FIVE_RAW = 65486  # -50 as a 16-bit two's complement value
NEW_ENTITY_KEYS = (
    "outdoor_comp_winter_start_temp",
    "outdoor_comp_winter_stop_temp",
    "outdoor_comp_winter_max_decrease",
    "outdoor_comp_summer_start_temp",
    "outdoor_comp_summer_stop_temp",
    "outdoor_comp_summer_max_decrease",
    "moisture_transfer_setpoint",
)


def _coordinator(*, homesolution: bool = False) -> SystemairDataUpdateCoordinator:
    coordinator = SystemairDataUpdateCoordinator.__new__(SystemairDataUpdateCoordinator)
    coordinator.client = SimpleNamespace(write_register=AsyncMock())
    coordinator.config_entry = SimpleNamespace(options={})
    coordinator._is_webapi = False
    coordinator._is_homesolution = homesolution
    coordinator.modbus_parameters = []
    coordinator.data = {}
    coordinator.async_update_listeners = MagicMock()  # type: ignore[method-assign]
    coordinator.async_refresh_after_write = AsyncMock()  # type: ignore[method-assign]
    return coordinator


class OutdoorCompensationTest(unittest.IsolatedAsyncioTestCase):
    """The documented 150..65136 range means -40.0..15.0 °C."""

    def test_register_definitions(self) -> None:
        """Winter limits allow sub-zero temperatures, summer limits are 15..50 °C."""
        for short in WINTER_REGISTERS:
            param = parameter_map[short]
            self.assertEqual((param.sig, param.scale_factor, param.min_value, param.max_value), (IntegerType.INT, 10, -400, 150))
        for short in SUMMER_REGISTERS:
            param = parameter_map[short]
            self.assertEqual((param.sig, param.scale_factor, param.min_value, param.max_value), (IntegerType.INT, 10, 150, 500))

    def test_entities_are_hidden_by_default(self) -> None:
        """The niche settings ship disabled."""
        descriptions = {d.key: d for d in number_module.NUMBERS}
        for key in NEW_ENTITY_KEYS:
            with self.subTest(key=key):
                self.assertFalse(descriptions[key].entity_registry_enabled_default)

    def test_negative_value_is_read_as_signed(self) -> None:
        """Raw 65486 reads back as -5.0 °C."""
        coordinator = _coordinator()
        param = parameter_map["REG_FAN_OUTDOOR_COMP_START_T_WINTER"]
        coordinator.data = {str(param.register - 1): MINUS_FIVE_RAW}
        self.assertEqual(coordinator.get_modbus_data(param), -5.0)

    async def test_negative_value_is_written_as_twos_complement(self) -> None:
        """Writing -5.0 °C sends the 16-bit raw value and reads back as -5.0."""
        coordinator = _coordinator()
        param = parameter_map["REG_FAN_OUTDOOR_COMP_START_T_WINTER"]
        await coordinator.set_modbus_data(param, -5.0)
        coordinator.client.write_register.assert_awaited_once_with(param.register, MINUS_FIVE_RAW)
        self.assertEqual(coordinator.get_modbus_data(param), -5.0)


if __name__ == "__main__":
    unittest.main()
