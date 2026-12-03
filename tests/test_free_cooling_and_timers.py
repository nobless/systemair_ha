"""Tests for free cooling status, timed mode countdown and filter date entities."""

# ruff: noqa: S101

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from homeassistant.components.sensor import SensorDeviceClass

from custom_components.systemair import binary_sensor as binary_sensor_module
from custom_components.systemair import sensor as sensor_module

# Example from section 1.3 of the SAVE Modbus variable list.
DOC_TIME_H = 37819
DOC_TIME_L = 28296
DOC_DATETIME = datetime(2024, 6, 10, 11, 16, 24, tzinfo=UTC)
REMAINING_SECONDS = 5400
NOT_RELIABLE = 3
FREE_COOLING_STATE_REGISTER = 4114
BLOCK_COUNTER_REGISTER = 4119
RELIABLE_TEMPERATURES_REGISTER = 4120
REMAINING_TIME_LOW_REGISTER = 1111
REMAINING_TIME_HIGH_REGISTER = 1112
FILTER_REPLACED_LOW_REGISTER = 7002


class FakeCoordinator:
    """Expose one register value to an entity."""

    def __init__(self, value: int | None) -> None:
        """Store the value returned for the entity register."""
        self.value = value
        self.data = {}

    def get_modbus_data(self, _register: object) -> int | None:
        """Return the configured register value."""
        return self.value


def _entity(module: object, entity_class: type, key: str, value: int | None) -> object:
    description = next(d for d in module.ENTITY_DESCRIPTIONS if d.key == key)
    entity = entity_class.__new__(entity_class)
    entity.coordinator = FakeCoordinator(value)
    entity.entity_description = description
    return entity


def sensor_entity(key: str, value: int | None) -> object:
    """Create a sensor without Home Assistant initialization."""
    return _entity(sensor_module, sensor_module.SystemairSensor, key, value)


class FreeCoolingAndTimersTest(unittest.TestCase):
    """New SAVE entities read the documented registers."""

    def test_descriptions_use_documented_registers(self) -> None:
        """Each new entity points at its register from the variable list."""
        sensors = {d.key: d for d in sensor_module.ENTITY_DESCRIPTIONS}
        binaries = {d.key: d for d in binary_sensor_module.ENTITY_DESCRIPTIONS}

        assert sensors["free_cooling_state"].registry.register == FREE_COOLING_STATE_REGISTER
        assert sensors["free_cooling_heater_block_counter"].registry.register == BLOCK_COUNTER_REGISTER
        assert binaries["free_cooling_reliable_temperatures"].registry.register == RELIABLE_TEMPERATURES_REGISTER
        assert sensors["user_mode_remaining_time"].registry.register == REMAINING_TIME_LOW_REGISTER
        assert sensors["user_mode_remaining_time"].registry.combine_with_32_bit == REMAINING_TIME_HIGH_REGISTER
        assert sensors["filter_last_replaced"].registry.register == FILTER_REPLACED_LOW_REGISTER
        assert sensors["filter_last_replaced"].device_class == SensorDeviceClass.TIMESTAMP

    def test_free_cooling_state_values(self) -> None:
        """All four documented states map to an enum option."""
        options = sensor_module.ENTITY_DESCRIPTIONS
        desc = next(d for d in options if d.key == "free_cooling_state")
        for value in range(4):
            state = sensor_entity("free_cooling_state", value).native_value
            assert state in desc.options
        assert sensor_entity("free_cooling_state", NOT_RELIABLE).native_value == "Temperatures not reliable"

    def test_reliable_temperatures_binary_sensor(self) -> None:
        """The reliable-temperatures flag maps 0/1 to off/on."""
        cls = binary_sensor_module.SystemairBinarySensor
        assert _entity(binary_sensor_module, cls, "free_cooling_reliable_temperatures", 0).is_on is False
        assert _entity(binary_sensor_module, cls, "free_cooling_reliable_temperatures", 1).is_on is True

    def test_filter_last_replaced_matches_documented_example(self) -> None:
        """The documented timestamp example converts to 2024-06-10 11:16:24 UTC."""
        raw = DOC_TIME_H * 65536 + DOC_TIME_L
        assert sensor_entity("filter_last_replaced", raw).native_value == DOC_DATETIME

    def test_filter_last_replaced_unset(self) -> None:
        """A zero or missing timestamp gives no date."""
        assert sensor_entity("filter_last_replaced", 0).native_value is None
        assert sensor_entity("filter_last_replaced", None).native_value is None

    def test_user_mode_remaining_time(self) -> None:
        """The combined 32-bit countdown is reported in seconds."""
        assert float(sensor_entity("user_mode_remaining_time", REMAINING_SECONDS).native_value) == REMAINING_SECONDS


if __name__ == "__main__":
    unittest.main()
