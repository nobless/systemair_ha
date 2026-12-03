"""Circulation pump entities only apply to units with water coils, so they ship disabled."""

# ruff: noqa: S101

from __future__ import annotations

import unittest

from custom_components.systemair import binary_sensor, number, sensor

PUMP_KEYS = {
    number: (
        "heating_circ_pump_start_temp",
        "heating_circ_pump_stop_delay",
        "cooling_circ_pump_stop_delay",
        "changeover_circ_pump_start_temp",
        "changeover_circ_pump_stop_delay",
        "extra_controller_circ_pump_start_temp",
        "extra_controller_circ_pump_stop_delay",
    ),
    sensor: (
        "heating_circ_pump_counter",
        "cooling_circ_pump_counter",
        "changeover_circ_pump_counter",
        "extra_controller_circ_pump_counter",
    ),
    binary_sensor: (
        "heating_circ_pump",
        "cooling_circ_pump",
        "changeover_circ_pump",
        "extra_controller_circ_pump",
        "changeover_feedback",
    ),
}


class WaterPumpEntitiesDisabledTest(unittest.TestCase):
    """Units with an electric heater have no circulation pumps."""

    def test_pump_entities_are_disabled_by_default(self) -> None:
        """Every circulation pump entity is hidden until the user enables it."""
        for module, keys in PUMP_KEYS.items():
            descriptions = {d.key: d for d in getattr(module, "NUMBERS", None) or module.ENTITY_DESCRIPTIONS}
            for key in keys:
                with self.subTest(key=key):
                    assert descriptions[key].entity_registry_enabled_default is False


if __name__ == "__main__":
    unittest.main()
