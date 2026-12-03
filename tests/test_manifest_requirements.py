"""Regression tests for the dependencies declared in the integration manifest."""

# ruff: noqa: PT009

from __future__ import annotations

import json
import unittest
from pathlib import Path

MANIFEST_PATH = Path("custom_components/systemair/manifest.json")


class ManifestRequirementsTest(unittest.TestCase):
    """Modbus comes from Home Assistant's modbus integration, not a pymodbus pin of our own."""

    def setUp(self) -> None:
        """Load the manifest."""
        self.manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    def test_no_pymodbus_requirement(self) -> None:
        """Home Assistant pins pymodbus itself; a second pin could make the integration uninstallable."""
        self.assertFalse([req for req in self.manifest["requirements"] if req.startswith(("pymodbus", "modbus-connection", "tmodbus"))])

    def test_depends_on_modbus(self) -> None:
        """The shared Modbus connections are handed out by the modbus integration."""
        self.assertIn("modbus", self.manifest["dependencies"])
