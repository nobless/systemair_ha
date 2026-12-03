"""Tests for the calculated heat recovery efficiency sensor."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from custom_components.systemair.profiles.save import SAVE_PROFILE
from custom_components.systemair.sensor import (
    HEAT_RECOVERY_EFFICIENCY_SENSOR,
    HEAT_RECOVERY_HOLD,
    SystemairHeatRecoveryEfficiencySensor,
    calculate_heat_recovery_efficiency,
    heater_temperature_rise,
)


class FakeCoordinator:
    """Minimal coordinator exposing register values by short name."""

    def __init__(self, model: str, values: dict[str, float | None]) -> None:
        """Store the model and fake register values."""
        self.data = {}
        self.config_entry = SimpleNamespace(options={}, runtime_data=SimpleNamespace(model=model, profile=SAVE_PROFILE))
        self._values = values

    def get_modbus_data(self, register: object) -> float | None:
        """Return a fake register value."""
        return self._values.get(register.short)


def efficiency_sensor(model: str, **values: float | None) -> SystemairHeatRecoveryEfficiencySensor:
    """Create the sensor without Home Assistant entity initialization."""
    entity = SystemairHeatRecoveryEfficiencySensor.__new__(SystemairHeatRecoveryEfficiencySensor)
    entity.coordinator = FakeCoordinator(model, values)
    entity.entity_description = HEAT_RECOVERY_EFFICIENCY_SENSOR
    return entity


class HeatRecoveryEfficiencyCalculationTest(unittest.TestCase):
    """The pure calculation guards against meaningless ratios."""

    def test_typical_winter_reading(self) -> None:
        """-5 °C outside, 22 °C extract and 17.95 °C supply is 85 %."""
        assert calculate_heat_recovery_efficiency(-5.0, 17.95, 22.0) == 85.0  # noqa: S101, PLR2004

    def test_small_temperature_difference_is_unknown(self) -> None:
        """Below a 5 K indoor/outdoor difference the ratio is mostly sensor noise."""
        assert calculate_heat_recovery_efficiency(19.0, 20.0, 22.0) is None  # noqa: S101

    def test_summer_cooling_recovery_uses_the_same_ratio(self) -> None:
        """Warmer outdoor air than extract air still gives a positive efficiency."""
        assert calculate_heat_recovery_efficiency(32.0, 26.0, 24.0) == 75.0  # noqa: S101, PLR2004

    def test_heater_rise_is_removed_from_supply(self) -> None:
        """The reheater's temperature rise does not count as recovered heat."""
        assert calculate_heat_recovery_efficiency(0.0, 22.0, 20.0, heater_rise_k=6.0) == 80.0  # noqa: S101, PLR2004

    def test_small_overshoot_is_clamped_and_large_one_rejected(self) -> None:
        """Sensor noise just above 100 % clamps, a broken reading is unknown."""
        assert calculate_heat_recovery_efficiency(0.0, 20.5, 20.0) == 100.0  # noqa: S101, PLR2004
        assert calculate_heat_recovery_efficiency(0.0, 30.0, 20.0) is None  # noqa: S101

    def test_missing_input_is_unknown(self) -> None:
        """Any missing temperature or unknown reheater rise gives no value."""
        assert calculate_heat_recovery_efficiency(None, 18.0, 22.0) is None  # noqa: S101
        assert calculate_heat_recovery_efficiency(-5.0, 18.0, 22.0, heater_rise_k=None) is None  # noqa: S101

    def test_heater_temperature_rise(self) -> None:
        """1206 W into 3600 m³/h of air warms it by 1 K."""
        assert heater_temperature_rise(1206.0, 3600.0) == 1.0  # noqa: S101
        assert heater_temperature_rise(0.0, None) == 0.0  # noqa: S101
        assert heater_temperature_rise(500.0, 0.0) is None  # noqa: S101


class HeatRecoveryEfficiencySensorTest(unittest.TestCase):
    """The entity reads SAVE registers and compensates for the reheater."""

    def test_heater_idle_uses_supply_temperature_directly(self) -> None:
        """With the heater off, SAT is the air leaving the heat exchanger."""
        sensor = efficiency_sensor(
            "VTR 250/B L 1000W",
            REG_SENSOR_OAT=-5.0,
            REG_SENSOR_SAT=17.95,
            REG_SENSOR_PDM_EAT_VALUE=22.0,
            REG_PWM_TRIAC_OUTPUT=0,
            REG_OUTPUT_SAF=50,
        )
        assert sensor.native_value == 85.0  # noqa: S101, PLR2004

    def test_heater_running_is_compensated_with_estimated_airflow(self) -> None:
        """The heater's rise is taken off using rated heater power and supply airflow."""
        # VTR 250/B: 307 m³/h max, 1000 W heater. 100 % fan and 30 % heater = 300 W into 307 m³/h ≈ 2.92 K.
        sensor = efficiency_sensor(
            "VTR 250/B L 1000W",
            REG_SENSOR_OAT=-10.0,
            REG_SENSOR_SAT=19.92,
            REG_SENSOR_PDM_EAT_VALUE=22.0,
            REG_PWM_TRIAC_OUTPUT=30,
            REG_OUTPUT_SAF=100,
        )
        assert sensor.native_value == 84.4  # noqa: S101, PLR2004

    def test_heater_running_on_unknown_model_is_unavailable(self) -> None:
        """Without model specs the reheater rise can't be estimated, so there is no value."""
        sensor = efficiency_sensor(
            "Unknown model",
            REG_SENSOR_OAT=-10.0,
            REG_SENSOR_SAT=20.0,
            REG_SENSOR_PDM_EAT_VALUE=22.0,
            REG_PWM_TRIAC_OUTPUT=30,
            REG_OUTPUT_SAF=100,
        )
        assert sensor.native_value is None  # noqa: S101

    def test_unknown_model_with_idle_heater_still_reports(self) -> None:
        """Model specs are only needed while the heater runs."""
        sensor = efficiency_sensor(
            "Unknown model",
            REG_SENSOR_OAT=-5.0,
            REG_SENSOR_SAT=17.95,
            REG_SENSOR_PDM_EAT_VALUE=22.0,
            REG_PWM_TRIAC_OUTPUT=0,
        )
        assert sensor.native_value == 85.0  # noqa: S101, PLR2004


class HeatRecoveryEfficiencyHoldTest(unittest.TestCase):
    """A poll that can't give an efficiency keeps the last good value for a while."""

    def _sensor(self) -> SystemairHeatRecoveryEfficiencySensor:
        return efficiency_sensor(
            "VTR 250/B L 1000W",
            REG_SENSOR_OAT=-5.0,
            REG_SENSOR_SAT=17.95,
            REG_SENSOR_PDM_EAT_VALUE=22.0,
            REG_PWM_TRIAC_OUTPUT=0,
            REG_OUTPUT_SAF=50,
        )

    def test_implausible_poll_keeps_last_value_then_expires(self) -> None:
        """Leftover heater heat (SAT far above extract) holds 85 %, then goes unavailable after the hold."""
        sensor = self._sensor()
        start = datetime(2026, 12, 3, 20, 0, tzinfo=UTC)
        with patch("custom_components.systemair.sensor.dt_util.utcnow", return_value=start):
            assert sensor.native_value == 85.0  # noqa: S101, PLR2004
        sensor.coordinator._values["REG_SENSOR_SAT"] = 26.0  # noqa: SLF001 -- (26 + 5) / 27 = 115 %
        with patch("custom_components.systemair.sensor.dt_util.utcnow", return_value=start + timedelta(minutes=10)):
            assert sensor.native_value == 85.0  # noqa: S101, PLR2004
            assert sensor.extra_state_attributes["held_from_last_reading"] is True  # noqa: S101
        with patch("custom_components.systemair.sensor.dt_util.utcnow", return_value=start + HEAT_RECOVERY_HOLD + timedelta(seconds=1)):
            assert sensor.native_value is None  # noqa: S101

    def test_fresh_value_replaces_held_one(self) -> None:
        """A valid poll always wins over the held value."""
        sensor = self._sensor()
        assert sensor.native_value == 85.0  # noqa: S101, PLR2004
        sensor.coordinator._values["REG_SENSOR_SAT"] = 15.25  # noqa: SLF001 -- 20.25 / 27 = 75 %
        assert sensor.native_value == 75.0  # noqa: S101, PLR2004
        assert sensor.extra_state_attributes["held_from_last_reading"] is False  # noqa: S101
