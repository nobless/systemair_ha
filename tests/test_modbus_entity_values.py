"""Alarm read blocks and sensor values checked against the SAVE Modbus variable list."""

# ruff: noqa: S101, SLF001

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

from homeassistant.const import UnitOfTime

from custom_components.systemair import sensor as sensor_module
from custom_components.systemair.entity import SystemairEntity
from custom_components.systemair.modbus import alarm_log_registers, alarm_parameters
from custom_components.systemair.profiles.save import (
    SAVE_PROFILE,
    SAVE_READ_BLOCKS_ALARM_DETAILS,
    SAVE_READ_BLOCKS_ALARM_HISTORY,
    SAVE_READ_BLOCKS_BASE,
)

# Alarm runs documented in the 2025 SAVE variable list: each alarm owns seven
# registers from its *_ERROR register on, at 15001-15189 and 15508-15549.
DOCUMENTED_ALARM_RUNS = (range(15001, 15190), range(15508, 15550))
DOCUMENTED_ALARM_LOG = range(15701, 15900)
CO2_PPM = 650


def _covered(blocks: tuple[tuple[int, int], ...]) -> set[int]:
    return {address for start, count in blocks for address in range(start, start + count)}


class FakeCoordinator:
    """Expose one register value to an entity."""

    def __init__(self, value: float | None) -> None:
        """Store the value returned for the entity register."""
        self.value = value
        self.data = {}

    def get_modbus_data(self, _register: object) -> float | None:
        """Return the configured register value."""
        return self.value


def sensor_entity(key: str, value: float | None) -> sensor_module.SystemairSensor:
    """Create a sensor without Home Assistant initialization."""
    entity = sensor_module.SystemairSensor.__new__(sensor_module.SystemairSensor)
    entity.coordinator = FakeCoordinator(value)
    entity.entity_description = next(d for d in sensor_module.ENTITY_DESCRIPTIONS if d.key == key)
    return entity


class AlarmReadBlocksTest(unittest.TestCase):
    """Alarm blocks read every exposed register and nothing undocumented."""

    def test_every_alarm_sensor_register_is_read(self) -> None:
        """Each alarm sensor's register is in a base or alarm detail block."""
        covered = _covered(SAVE_READ_BLOCKS_BASE + SAVE_READ_BLOCKS_ALARM_DETAILS)
        missing = [param.short for param in alarm_parameters.values() if param.register not in covered]
        assert missing == []

    def test_alarm_detail_blocks_stay_in_documented_runs(self) -> None:
        """No detail block reaches into the undefined gaps between alarm runs."""
        for start, count in SAVE_READ_BLOCKS_ALARM_DETAILS:
            block = range(start, start + count)
            assert any(block[0] in run and block[-1] in run for run in DOCUMENTED_ALARM_RUNS), (start, count)

    def test_alarm_history_blocks_cover_the_log_only(self) -> None:
        """History blocks read all 20 log entries and stay inside the documented log."""
        covered = _covered(SAVE_READ_BLOCKS_ALARM_HISTORY)
        needed = {address for log in alarm_log_registers for name, address in log.items() if name != "log_num"}
        assert needed <= covered
        assert covered <= set(DOCUMENTED_ALARM_LOG)


class SensorValueTest(unittest.TestCase):
    """Sensor values that read wrong on a live VTR 250."""

    def test_co2_zero_means_no_sensor(self) -> None:
        """0 ppm is what the unit reports without a CO2 sensor, so show unknown."""
        assert sensor_entity("co2_level", 0).native_value is None
        assert float(sensor_entity("co2_level", CO2_PPM).native_value) == CO2_PPM

    def test_eft_is_disabled_by_default(self) -> None:
        """The efficiency sensor is an accessory, so its entity starts disabled."""
        desc = next(d for d in sensor_module.ENTITY_DESCRIPTIONS if d.key == "efficiency_temperature_sensor_eft")
        assert desc.entity_registry_enabled_default is False

    def test_counters_show_whole_seconds(self) -> None:
        """Second counters display without decimals, and the filter timer in days."""
        descriptions = {d.key: d for d in sensor_module.ENTITY_DESCRIPTIONS}
        for key in (
            "heating_circ_pump_counter",
            "cooling_circ_pump_counter",
            "changeover_circ_pump_counter",
            "extra_controller_circ_pump_counter",
            "free_cooling_heater_block_counter",
            "user_mode_remaining_time",
            "filter_remaining_time",
        ):
            assert descriptions[key].suggested_display_precision == 0, key
        assert descriptions["filter_remaining_time"].suggested_unit_of_measurement == UnitOfTime.DAYS


class AlarmDetailAvailabilityTest(unittest.TestCase):
    """Alarm detail sensors are unavailable, not Unknown, while their registers aren't polled."""

    def _alarm_sensor(self, short: str, *, details_enabled: bool) -> sensor_module.SystemairSensor:
        entity = sensor_entity(f"alarm_{short.lower()}", 0)
        coordinator = entity.coordinator
        coordinator.alarm_details_enabled = details_enabled
        coordinator.last_update_success = True
        coordinator.config_entry = SimpleNamespace(runtime_data=SimpleNamespace(profile=SAVE_PROFILE), data={})
        entity._is_homesolution = False
        return entity

    def test_detail_alarm_unavailable_when_option_off(self) -> None:
        """A filter alarm read from 15142 is unavailable with alarm details off."""
        assert self._alarm_sensor("REG_ALARM_FILTER_ALARM", details_enabled=False)._needs_alarm_details() is True
        with patch.object(SystemairEntity, "available", new_callable=PropertyMock, return_value=True):
            assert self._alarm_sensor("REG_ALARM_FILTER_ALARM", details_enabled=False).available is False
            assert self._alarm_sensor("REG_ALARM_FILTER_ALARM", details_enabled=True).available is True

    def test_type_flags_stay_available(self) -> None:
        """Alarm type flags come from the base poll, so the option doesn't hide them."""
        with patch.object(SystemairEntity, "available", new_callable=PropertyMock, return_value=True):
            assert self._alarm_sensor("REG_ALARM_TYPE_C", details_enabled=False).available is True
