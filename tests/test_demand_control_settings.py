"""Demand control settings map to the documented SAVE holding registers."""

# ruff: noqa: PT009

from __future__ import annotations

import unittest

from custom_components.systemair import number as number_module
from custom_components.systemair import select as select_module
from custom_components.systemair import switch as switch_module
from custom_components.systemair.profiles.save import SAVE_READ_BLOCKS_BASE

EXPECTED = {
    ("switch", "rh_demand_control"): 1035,
    ("switch", "co2_demand_control"): 1044,
    ("number", "co2_setpoint"): 1043,
    ("select", "demand_control_min_fan_level"): 1121,
    ("select", "demand_control_max_fan_level"): 1122,
}
HIDDEN_BY_DEFAULT = {("switch", "co2_demand_control"), ("number", "co2_setpoint")}


def _descriptions() -> dict[tuple[str, str], object]:
    return {
        **{("switch", d.key): d for d in switch_module.ENTITY_DESCRIPTIONS},
        **{("number", d.key): d for d in number_module.NUMBERS},
        **{("select", d.key): d for d in select_module.ENTITY_DESCRIPTIONS},
    }


class DemandControlSettingsTest(unittest.TestCase):
    """RH and CO2 demand control are configurable over Modbus."""

    def test_registers_and_polling(self) -> None:
        """Each entity uses its register, and the register is polled."""
        descriptions = _descriptions()
        for key, register in EXPECTED.items():
            with self.subTest(key=key):
                self.assertEqual(descriptions[key].registry.register, register)
                self.assertTrue(any(start <= register < start + count for start, count in SAVE_READ_BLOCKS_BASE))

    def test_co2_entities_hidden_by_default(self) -> None:
        """CO2 settings need a CO2 sensor, so they ship disabled; the rest are enabled."""
        descriptions = _descriptions()
        for key in EXPECTED:
            with self.subTest(key=key):
                self.assertEqual(descriptions[key].entity_registry_enabled_default, key not in HIDDEN_BY_DEFAULT)

    def test_fan_level_options_match_register_range(self) -> None:
        """Min level allows Low/Normal, max level allows Normal/High/Maximum."""
        descriptions = _descriptions()
        min_level = descriptions[("select", "demand_control_min_fan_level")]
        max_level = descriptions[("select", "demand_control_max_fan_level")]
        self.assertEqual(min_level.options_map, {2: "low", 3: "normal"})
        self.assertEqual(max_level.options_map, {3: "normal", 4: "high", 5: "maximum"})
        self.assertEqual(
            (min(min_level.options_map), max(min_level.options_map)), (min_level.registry.min_value, min_level.registry.max_value)
        )
        self.assertEqual(
            (min(max_level.options_map), max(max_level.options_map)), (max_level.registry.min_value, max_level.registry.max_value)
        )


if __name__ == "__main__":
    unittest.main()
