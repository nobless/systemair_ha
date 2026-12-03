"""Tests for the debug log lines that help diagnose connection problems."""

# ruff: noqa: D102, PT009

from __future__ import annotations

import logging
import unittest

from custom_components.systemair.config_flow import _log_input
from custom_components.systemair.const import LOGGER
from custom_components.systemair.coordinator import _log_register_changes


class DebugLoggingTest(unittest.TestCase):
    """Debug output names registers and never contains credentials."""

    def test_flow_input_hides_credentials(self) -> None:
        with self.assertLogs(LOGGER, level=logging.DEBUG) as logs:
            _log_input("homesolution", {"username": "me@example.com", "password": "hunter2", "ip_address": "10.0.0.7"})
        output = "\n".join(logs.output)
        self.assertNotIn("hunter2", output)
        self.assertNotIn("me@example.com", output)
        self.assertIn("10.0.0.7", output)

    def test_changed_registers_use_one_based_addresses_and_names(self) -> None:
        with self.assertLogs(LOGGER, level=logging.DEBUG) as logs:
            _log_register_changes({"1160": 2, "2000": 210}, {"1160": 3, "2000": 210})
        output = "\n".join(logs.output)
        self.assertIn("1 changed", output)
        self.assertIn("REG_USERMODE_MODE(1161) 2->3", output)
        self.assertNotIn("2001", output)


if __name__ == "__main__":
    unittest.main()
