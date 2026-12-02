"""The estimated energy sensor must not credit outages at the post-outage power."""

# ruff: noqa: PT009, SLF001

from __future__ import annotations

import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.util import dt as dt_util

from custom_components.systemair.sensor import SystemairEnergySensor


def _sensor(*, success: bool) -> SystemairEnergySensor:
    sensor = SystemairEnergySensor.__new__(SystemairEnergySensor)
    sensor.coordinator = SimpleNamespace(last_update_success=success)
    sensor._power_sensor = SimpleNamespace(native_value=1000.0)
    sensor._attr_native_value = 5.0
    sensor._last_update = dt_util.utcnow() - timedelta(hours=10)
    sensor.async_write_ha_state = lambda: None
    return sensor


class EnergySensorGapTest(unittest.TestCase):
    """Verify energy integration across failed polls."""

    def test_failed_update_resets_integration_baseline(self) -> None:
        """A failed poll drops the baseline so the gap is not integrated later."""
        sensor = _sensor(success=False)
        sensor._handle_coordinator_update()

        self.assertIsNone(sensor._last_update)
        self.assertEqual(sensor._attr_native_value, 5.0)

        sensor.coordinator.last_update_success = True
        sensor._handle_coordinator_update()
        self.assertEqual(sensor._attr_native_value, 5.0)
        self.assertIsNotNone(sensor._last_update)

    def test_successful_update_integrates_elapsed_time(self) -> None:
        """Normal consecutive polls still accumulate energy."""
        sensor = _sensor(success=True)
        now = sensor._last_update + timedelta(minutes=6)
        with patch("custom_components.systemair.sensor.dt_util.utcnow", return_value=now):
            sensor._handle_coordinator_update()

        self.assertAlmostEqual(sensor._attr_native_value, 5.1)
