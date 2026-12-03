"""Tests for the calculated heat recovery power sensor and the bundled dashboard card."""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from custom_components.systemair.profiles.save import SAVE_PROFILE
from custom_components.systemair.sensor import (
    HEAT_RECOVERY_POWER_SENSOR,
    SystemairHeatRecoveryPowerSensor,
    calculate_recovered_heat_power,
    eft_not_fitted,
)

CARD = Path(__file__).parent.parent / "custom_components" / "systemair" / "frontend" / "systemair-airflow-card.js"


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


def power_sensor(model: str, **values: float | None) -> SystemairHeatRecoveryPowerSensor:
    """Create the sensor without Home Assistant entity initialization."""
    entity = SystemairHeatRecoveryPowerSensor.__new__(SystemairHeatRecoveryPowerSensor)
    entity.coordinator = FakeCoordinator(model, values)
    entity.entity_description = HEAT_RECOVERY_POWER_SENSOR
    return entity


class RecoveredHeatCalculationTest(unittest.TestCase):
    """Recovered heat is airflow x heat capacity of air x supply-side temperature rise."""

    def test_typical_winter_reading(self) -> None:
        """186 m³/h warmed from 1.1 °C to 18.7 °C is about 1.1 kW."""
        assert calculate_recovered_heat_power(186, 1.1, 18.7) == 1097  # noqa: S101, PLR2004

    def test_heater_rise_is_not_recovered_heat(self) -> None:
        """The reheater's share of the supply temperature is taken off first."""
        assert calculate_recovered_heat_power(300, 0.0, 20.0, heater_rise_k=5.0) == 1508  # noqa: S101, PLR2004

    def test_summer_cooling_recovery_is_negative(self) -> None:
        """Cooling the incoming air gives a negative value."""
        assert calculate_recovered_heat_power(200, 30.0, 26.0) < 0  # noqa: S101

    def test_missing_input_or_stopped_fan(self) -> None:
        """Missing inputs are unknown, a stopped fan recovers nothing."""
        assert calculate_recovered_heat_power(None, 0.0, 20.0) is None  # noqa: S101
        assert calculate_recovered_heat_power(200, 0.0, 20.0, heater_rise_k=None) is None  # noqa: S101
        assert calculate_recovered_heat_power(0, 0.0, 20.0) == 0.0  # noqa: S101


class RecoveredHeatSensorTest(unittest.TestCase):
    """The sensor reads airflow and temperatures from the coordinator."""

    def test_vtr_250_with_idle_heater(self) -> None:
        """VTR 250/B at 50 % supply fan, heater idle."""
        sensor = power_sensor(
            "VTR 250/B L 1000W",
            REG_OUTPUT_SAF=50,
            REG_SENSOR_OAT=0.0,
            REG_SENSOR_SAT=18.0,
            REG_SENSOR_PDM_EAT_VALUE=22.0,
            REG_PWM_TRIAC_OUTPUT=0,
        )
        value = sensor.native_value
        assert value is not None  # noqa: S101
        assert value > 0  # noqa: S101
        assert sensor.extra_state_attributes["reheater_correction_k"] == 0.0  # noqa: S101


class AirflowCardTest(unittest.TestCase):
    """The dashboard card ships with the integration and uses existing translation keys."""

    def test_card_is_bundled(self) -> None:
        """The card file exists and registers its element."""
        text = CARD.read_text(encoding="utf-8")
        assert "customElements.define(CARD_TYPE" in text  # noqa: S101
        assert '"heat_recovery_power"' in text  # noqa: S101

    def test_clicks_are_bound_to_the_diagram(self) -> None:
        """Values open their entity: the handler must sit on the diagram, not the first svg (the settings icon)."""
        text = CARD.read_text(encoding="utf-8")
        assert 'querySelector("svg.diagram")' in text  # noqa: S101
        assert text.count('<svg class="diagram"') == 1  # noqa: S101


class EftNotFittedTest(unittest.TestCase):
    """A 0.0 °C EFT reading means no sensor unless outdoor or extract air is near freezing."""

    def test_zero_with_mild_weather_is_not_fitted(self) -> None:
        """Exhaust air can't be 0 °C between 6.7 °C outdoor and 19.1 °C extract air."""
        coordinator = FakeCoordinator("VTR 250/B L 1000W", {"REG_SENSOR_OAT": 6.7, "REG_SENSOR_PDM_EAT_VALUE": 19.1})
        assert eft_not_fitted(0.0, coordinator)  # noqa: S101

    def test_zero_in_frost_is_a_real_reading(self) -> None:
        """At -10 °C outdoor a real exhaust sensor can read 0 °C."""
        coordinator = FakeCoordinator("VTR 250/B L 1000W", {"REG_SENSOR_OAT": -10.0, "REG_SENSOR_PDM_EAT_VALUE": 21.0})
        assert not eft_not_fitted(0.0, coordinator)  # noqa: S101

    def test_non_zero_is_trusted(self) -> None:
        """Any other value is a sensor reading."""
        coordinator = FakeCoordinator("VTR 250/B L 1000W", {"REG_SENSOR_OAT": 6.7, "REG_SENSOR_PDM_EAT_VALUE": 19.1})
        assert not eft_not_fitted(9.3, coordinator)  # noqa: S101


class RecoveredHeatLimitTest(unittest.TestCase):
    """Recovered heat can't exceed what a perfect exchanger moves from the extract air."""

    def test_supply_above_extract_is_capped(self) -> None:
        """6.9 °C outdoor, 19.0 °C extract, 20.2 °C supply with the heater off: capped at the extract-side maximum."""
        capped = calculate_recovered_heat_power(92, 6.9, 20.2, 0.0, extract_c=19.0, extract_airflow_m3h=95)
        assert capped == round(92 / 3600 * 1206 * (19.0 - 6.9))  # noqa: S101

    def test_normal_reading_is_unchanged(self) -> None:
        """Below the limit nothing changes."""
        assert calculate_recovered_heat_power(186, 1.1, 18.7, 0.0, extract_c=22.4, extract_airflow_m3h=192) == 1097  # noqa: S101, PLR2004

    def test_summer_cooling_is_capped_too(self) -> None:
        """30 °C outside, 24 °C extract: cooling can't exceed the 6 K difference."""
        capped = calculate_recovered_heat_power(200, 30.0, 22.0, 0.0, extract_c=24.0, extract_airflow_m3h=200)
        assert capped == round(200 / 3600 * 1206 * (24.0 - 30.0))  # noqa: S101
