"""Supply and extract fan level selects for each user mode (HR 1135-1148)."""

# ruff: noqa: PT009

from __future__ import annotations

import unittest

from custom_components.systemair import select as select_module
from custom_components.systemair.profiles.save import SAVE_READ_BLOCKS_BASE

# key: (register, documented options)
EXPECTED = {
    "crowded_supply_fan_level": (1135, ["normal", "high", "maximum"]),
    "crowded_extract_fan_level": (1136, ["normal", "high", "maximum"]),
    "refresh_supply_fan_level": (1137, ["normal", "high", "maximum"]),
    "refresh_extract_fan_level": (1138, ["normal", "high", "maximum"]),
    "fireplace_supply_fan_level": (1139, ["normal", "high", "maximum"]),
    "fireplace_extract_fan_level": (1140, ["minimum", "low", "normal"]),
    "away_supply_fan_level": (1141, ["off", "minimum", "low", "normal"]),
    "away_extract_fan_level": (1142, ["off", "minimum", "low", "normal"]),
    "holiday_supply_fan_level": (1143, ["off", "minimum", "low", "normal"]),
    "holiday_extract_fan_level": (1144, ["off", "minimum", "low", "normal"]),
    "cooker_hood_supply_fan_level": (1145, ["minimum", "low", "normal", "high", "maximum"]),
    "cooker_hood_extract_fan_level": (1146, ["minimum", "low", "normal", "high", "maximum"]),
    "vacuum_cleaner_supply_fan_level": (1147, ["minimum", "low", "normal", "high", "maximum"]),
    "vacuum_cleaner_extract_fan_level": (1148, ["minimum", "low", "normal", "high", "maximum"]),
}


class UserModeFanLevelsTest(unittest.TestCase):
    """Each user mode's fan levels follow the Modbus variable list."""

    def test_selects(self) -> None:
        """Register, options and polling match; all ship disabled."""
        descriptions = {d.key: d for d in select_module.ENTITY_DESCRIPTIONS}
        for key, (register, options) in EXPECTED.items():
            with self.subTest(key=key):
                description = descriptions[key]
                self.assertEqual(description.registry.register, register)
                self.assertEqual(list(description.options_map.values()), options)
                self.assertFalse(description.entity_registry_enabled_default)
                self.assertTrue(any(start <= register < start + count for start, count in SAVE_READ_BLOCKS_BASE))


if __name__ == "__main__":
    unittest.main()
