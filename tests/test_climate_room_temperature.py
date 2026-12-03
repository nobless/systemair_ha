"""The climate entity can show a Home Assistant room sensor as its current temperature."""

# ruff: noqa: S101, PLR2004

from __future__ import annotations

import unittest
from types import SimpleNamespace

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE, UnitOfTemperature

from custom_components.systemair.const import CONF_ROOM_TEMPERATURE_ENTITY
from tests.test_save_climate_fan_state import climate_entity

ROOM_SENSOR = "sensor.living_room_temperature"
SUPPLY = 17.5


class FakeStates:
    """Minimal state machine holding one sensor state."""

    def __init__(self) -> None:
        """Start with no states."""
        self.states: dict[str, SimpleNamespace] = {}

    def set(self, entity_id: str, state: str, unit: str | None = UnitOfTemperature.CELSIUS) -> None:
        """Store a state with its unit."""
        attributes = {} if unit is None else {ATTR_UNIT_OF_MEASUREMENT: unit}
        self.states[entity_id] = SimpleNamespace(state=state, attributes=attributes)

    def get(self, entity_id: str) -> SimpleNamespace | None:
        """Return a stored state."""
        return self.states.get(entity_id)


def room_entity(options: dict[str, str]) -> tuple[object, FakeStates]:
    """Create a SAVE climate entity with options and a fake hass state machine."""
    entity, coordinator = climate_entity(actual=2)
    coordinator.values.update({"REG_TC_CONTROL_MODE": 0, "REG_SENSOR_SAT": SUPPLY})
    coordinator.config_entry.options = options
    states = FakeStates()
    entity.hass = SimpleNamespace(states=states)
    return entity, states


class ClimateRoomTemperatureTest(unittest.TestCase):
    """Current temperature follows the chosen room sensor, falling back to the unit."""

    def test_without_option_the_unit_sensor_is_used(self) -> None:
        """No option keeps today's behaviour and adds no attributes."""
        entity, states = room_entity({})
        states.set(ROOM_SENSOR, "21.3")
        assert entity.native_current_temperature == SUPPLY
        assert entity.extra_state_attributes is None

    def test_room_sensor_value_is_the_current_temperature(self) -> None:
        """A numeric room sensor replaces the unit's reading."""
        entity, states = room_entity({CONF_ROOM_TEMPERATURE_ENTITY: ROOM_SENSOR})
        states.set(ROOM_SENSOR, "21.3")
        assert entity.native_current_temperature == 21.3
        assert entity.extra_state_attributes == {
            "room_temperature_entity": ROOM_SENSOR,
            "current_temperature_source": "room_sensor",
            "unit_current_temperature": SUPPLY,
        }

    def test_fahrenheit_room_sensor_is_converted(self) -> None:
        """The entity's native unit is Celsius, so other units are converted."""
        entity, states = room_entity({CONF_ROOM_TEMPERATURE_ENTITY: ROOM_SENSOR})
        states.set(ROOM_SENSOR, "68", UnitOfTemperature.FAHRENHEIT)
        assert entity.native_current_temperature == 20.0

    def test_unusable_room_sensor_falls_back_to_the_unit(self) -> None:
        """Missing, unavailable or non-numeric states fall back to the unit's sensor."""
        entity, states = room_entity({CONF_ROOM_TEMPERATURE_ENTITY: ROOM_SENSOR})
        assert entity.native_current_temperature == SUPPLY
        states.set(ROOM_SENSOR, STATE_UNAVAILABLE)
        assert entity.native_current_temperature == SUPPLY
        states.set(ROOM_SENSOR, "warm")
        assert entity.native_current_temperature == SUPPLY
        assert entity.extra_state_attributes["current_temperature_source"] == "unit"


if __name__ == "__main__":
    unittest.main()
