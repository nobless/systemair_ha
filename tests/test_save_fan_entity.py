"""SAVE fan entity maps Low/Normal/High to percentages and user modes to presets."""

# ruff: noqa: S101

from __future__ import annotations

import unittest

from custom_components.systemair.const import PRESET_MODE_AWAY, PRESET_MODE_MANUAL
from custom_components.systemair.fan import SystemairFan
from tests.test_save_climate_fan_state import FakeCoordinator

LOW, NORMAL, HIGH = 2, 3, 4
MANUAL_MODE_REGISTER_VALUE = 1
AWAY_COMMAND = 6
AWAY_USER_MODE = 5
PCT_LOW, PCT_NORMAL, PCT_HIGH = 33, 66, 100
DEMAND_LEVEL, EXTERNAL_LEVEL = 6, 7
AUTO_USER_MODE, MANUAL_USER_MODE = 0, 1
MANUAL_COMMAND = 2
DEMAND_SAF_OUTPUT = 29


def fan_entity(**values: float | None) -> tuple[SystemairFan, FakeCoordinator]:
    """Create a real SAVE fan entity with selected live inputs."""
    coordinator = FakeCoordinator(
        {
            "REG_SPEED_INDICATION_APP": values.get("actual"),
            "REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF": values.get("manual"),
            "REG_USERMODE_MODE": values.get("user_mode"),
            "REG_OUTPUT_SAF": values.get("saf_output"),
            "REG_OUTPUT_EAF": values.get("eaf_output"),
            "REG_ECO_MODE_ON_OFF": values.get("eco_on"),
            "REG_ECO_MODE_ACTIVE": values.get("eco_active"),
        }
    )
    return SystemairFan(coordinator), coordinator


class SaveFanEntityTest(unittest.IsolatedAsyncioTestCase):
    """Fan state and commands use the same registers as the climate entity."""

    def test_percentage_follows_actual_level(self) -> None:
        """Minimum and Maximum fold into Low and High."""
        expected = {1: PCT_LOW, LOW: PCT_LOW, NORMAL: PCT_NORMAL, HIGH: PCT_HIGH, 5: PCT_HIGH}
        for level, pct in expected.items():
            with self.subTest(level=level):
                entity, _ = fan_entity(actual=level, saf_output=50, eaf_output=50)
                assert entity.is_on is True
                assert entity.percentage == pct

    def test_demand_and_external_levels_report_fan_output(self) -> None:
        """Demand/External control has no step, so the supply fan output is the speed, never 0 while running."""
        for level in (DEMAND_LEVEL, EXTERNAL_LEVEL):
            with self.subTest(level=level):
                entity, _ = fan_entity(actual=level, saf_output=29, eaf_output=30)
                assert entity.is_on is True
                assert entity.percentage == DEMAND_SAF_OUTPUT
        entity, _ = fan_entity(actual=DEMAND_LEVEL, saf_output=0.4, eaf_output=30)
        assert entity.percentage == 1

    def test_eco_mode_attributes(self) -> None:
        """The fan card shows whether ECO mode is on and active."""
        entity, _ = fan_entity(eco_on=True, eco_active=False)
        assert entity.extra_state_attributes == {"eco_mode": True, "eco_mode_active": False}
        assert fan_entity()[0].extra_state_attributes is None

    def test_stopped_fans_report_off(self) -> None:
        """Zero fan outputs mean off and 0 %."""
        entity, _ = fan_entity(actual=0, saf_output=0, eaf_output=0)
        assert entity.is_on is False
        assert entity.percentage == 0

    def test_preset_mode(self) -> None:
        """User mode register maps to the climate preset names."""
        assert fan_entity(user_mode=MANUAL_MODE_REGISTER_VALUE)[0].preset_mode == PRESET_MODE_MANUAL
        assert fan_entity(user_mode=AWAY_USER_MODE)[0].preset_mode == PRESET_MODE_AWAY

    async def test_set_percentage_writes_manual_level(self) -> None:
        """Percentages map to Low/Normal/High and 0 % stops the fans."""
        entity, coordinator = fan_entity(actual=NORMAL, user_mode=MANUAL_USER_MODE)
        await entity.async_set_percentage(PCT_LOW)
        await entity.async_set_percentage(PCT_HIGH)
        await entity.async_set_percentage(0)
        assert coordinator.writes == [
            ("REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF", LOW),
            ("REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF", HIGH),
            ("REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF", 0),
        ]

    async def test_set_percentage_in_auto_switches_to_manual(self) -> None:
        """The manual level only applies in Manual mode, so leave Auto first."""
        entity, coordinator = fan_entity(actual=DEMAND_LEVEL, user_mode=AUTO_USER_MODE)
        await entity.async_set_percentage(PCT_HIGH)
        assert coordinator.writes == [
            ("REG_USERMODE_HMI_CHANGE_REQUEST", MANUAL_COMMAND),
            ("REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF", HIGH),
        ]

    async def test_turn_on_with_preset(self) -> None:
        """Turning on with a preset sends the user mode change request."""
        entity, coordinator = fan_entity()
        await entity.async_turn_on(preset_mode=PRESET_MODE_AWAY)
        assert coordinator.writes == [("REG_USERMODE_HMI_CHANGE_REQUEST", AWAY_COMMAND)]


if __name__ == "__main__":
    unittest.main()
