"""Temperature settings stored as °C x 10 must be scaled for display and writes."""

# ruff: noqa: PT009

from __future__ import annotations

import unittest

from custom_components.systemair.modbus import parameter_map

DECI_CELSIUS_SETTINGS = (
    "REG_ECO_T_Y1_OFFSET",
    "REG_HEATER_CIRC_PUMP_START_T",
    "REG_EXTRA_CONTROLLER_CIRC_PUMP_START_T",
    "REG_CHANGE_OVER_CIRC_PUMP_START_T",
)


class TemperatureSettingScalingTest(unittest.TestCase):
    """Number entities with 0.1 °C steps are backed by x10 registers."""

    def test_deci_celsius_settings_have_scale_factor(self) -> None:
        """Raw 100 for ECO offset means 10.0 °C, not 100 °C."""
        for short in DECI_CELSIUS_SETTINGS:
            with self.subTest(short=short):
                self.assertEqual(parameter_map[short].scale_factor, 10)
