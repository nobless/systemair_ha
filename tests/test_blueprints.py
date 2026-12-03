"""Automation blueprints load, validate and reference only real integration features."""

# ruff: noqa: PT009, PT027, D102

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from homeassistant.components.automation.config import PLATFORM_SCHEMA
from homeassistant.components.blueprint import models, schemas
from homeassistant.core import HomeAssistant
from homeassistant.helpers import template as template_helper
from homeassistant.util.percentage import ordered_list_item_to_percentage
from homeassistant.util.yaml import load_yaml

from custom_components.systemair.climate import PRESET_MODE_TO_VALUE_MAP
from custom_components.systemair.fan import MANUAL_SPEED_LEVELS

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).parent.parent
BLUEPRINT_DIR = ROOT / "blueprints" / "automation" / "systemair"
BLUEPRINTS = sorted(BLUEPRINT_DIR.glob("*.yaml"))
# The Ventilation fan entity (fan.py) only offers these user modes.
FAN_PRESETS = {"auto", "manual", "crowded", "refresh", "fireplace", "away", "holiday"}

EXAMPLE_VALUES = {
    "fan_entity": "fan.ventilation",
    "humidity_sensor": "sensor.bathroom_humidity",
    "trigger_entity": "switch.fireplace",
    "people": ["person.a", "person.b"],
    "guest_toggle": ["input_boolean.guests"],
    "filter_sensor": "sensor.filter_remaining_time",
    "notify_entities": ["notify.phone"],
    "alarm_entities": ["sensor.active_alarms"],
    "air_sensor": "sensor.pm25",
    "price_sensor": "sensor.electricity_price",
    "eco_switch": "switch.eco_mode",
    "eco_offset": "number.eco_mode_temperature_offset",
    "supply_select": "select.fireplace_supply_fan_level",
    "extract_select": "select.fireplace_extract_fan_level",
}


def _example_inputs(blueprint: models.Blueprint) -> dict:
    values = {}
    for name in blueprint.inputs:
        if name in EXAMPLE_VALUES:
            values[name] = EXAMPLE_VALUES[name]
    return values


def _walk(node: object) -> Iterator[object]:
    if isinstance(node, dict):
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)
    else:
        yield node


class BlueprintTest(unittest.IsolatedAsyncioTestCase):
    """Validate every shipped blueprint against Home Assistant's schemas."""

    async def asyncSetUp(self) -> None:
        """Create a bare Home Assistant core; template schemas must be built inside its loop."""
        self._tmp = tempfile.TemporaryDirectory()
        self.hass = HomeAssistant(self._tmp.name)
        self.hass.config.config_dir = self._tmp.name

    async def asyncTearDown(self) -> None:
        """Stop the core and remove the temporary config directory."""
        await self.hass.async_stop(force=True)
        self._tmp.cleanup()

    def test_blueprints_exist(self) -> None:
        self.assertEqual(len(BLUEPRINTS), 10)

    async def test_each_blueprint_is_valid(self) -> None:
        for path in BLUEPRINTS:
            with self.subTest(blueprint=path.name):
                raw = load_yaml(str(path))
                blueprint = models.Blueprint(raw, expected_domain="automation", path=path.name, schema=schemas.BLUEPRINT_SCHEMA)
                self.assertEqual(blueprint.metadata["domain"], "automation")
                self.assertTrue(blueprint.metadata["name"].startswith("Systemair - "))
                self.assertIn("source_url", blueprint.metadata)

                config = {
                    "use_blueprint": {"path": f"systemair/{path.name}", "input": _example_inputs(blueprint)},
                }
                inputs = models.BlueprintInputs(blueprint, config)
                inputs.validate()
                automation = inputs.async_substitute()
                # The substituted automation is a normal automation config.
                PLATFORM_SCHEMA({"alias": "t", **automation})

    def test_every_input_is_used(self) -> None:
        for path in BLUEPRINTS:
            with self.subTest(blueprint=path.name):
                text = path.read_text(encoding="utf-8")
                declared = set(load_yaml(str(path))["blueprint"]["input"])
                used = set(re.findall(r"!input (\w+)", text))
                self.assertEqual(declared - used, set(), "declared but unused inputs")
                self.assertEqual(used - declared, set(), "undeclared inputs")

    async def test_templates_compile(self) -> None:
        for path in BLUEPRINTS:
            with self.subTest(blueprint=path.name):
                blueprint = models.Blueprint(
                    load_yaml(str(path)), expected_domain="automation", path=path.name, schema=schemas.BLUEPRINT_SCHEMA
                )
                config = {"use_blueprint": {"path": f"systemair/{path.name}", "input": _example_inputs(blueprint)}}
                automation = models.BlueprintInputs(blueprint, config).async_substitute()
                for value in _walk(automation):
                    if isinstance(value, template_helper.Template):
                        value.ensure_valid()
                    elif isinstance(value, str) and ("{{" in value or "{%" in value):
                        template_helper.Template(value, self.hass).ensure_valid()

    def test_only_real_fan_presets_are_used(self) -> None:
        self.assertTrue(set(PRESET_MODE_TO_VALUE_MAP) >= FAN_PRESETS)
        for path in BLUEPRINTS:
            with self.subTest(blueprint=path.name):
                text = path.read_text(encoding="utf-8")
                for match in re.finditer(r"preset_mode:\s*([a-z_]+)\s*$", text, re.MULTILINE):
                    self.assertIn(match.group(1), FAN_PRESETS)
                for match in re.finditer(r"\[([a-z_', ]+)\]", text):
                    for item in re.findall(r"'([a-z_]+)'", match.group(1)):
                        if item in {"cooker_hood", "vacuum_cleaner"}:
                            self.fail(f"{item} cannot be requested on the fan entity")

    def test_percentages_match_manual_levels(self) -> None:
        """Low/Normal/High map to 33/66/100 % on the fan (three manual steps)."""
        self.assertEqual([ordered_list_item_to_percentage(MANUAL_SPEED_LEVELS, level) for level in MANUAL_SPEED_LEVELS], [33, 66, 100])

    def test_filter_sensor_is_a_duration_sensor(self) -> None:
        text = (BLUEPRINT_DIR / "filter_reminder.yaml").read_text(encoding="utf-8")
        self.assertIn("device_class: duration", text)
        icons = json.loads((ROOT / "custom_components" / "systemair" / "icons.json").read_text(encoding="utf-8"))
        self.assertIn("filter_remaining_time", icons["entity"]["sensor"])

    async def test_invalid_input_is_rejected(self) -> None:
        path = BLUEPRINT_DIR / "bathroom_boost.yaml"
        blueprint = models.Blueprint(load_yaml(str(path)), expected_domain="automation", path=path.name, schema=schemas.BLUEPRINT_SCHEMA)
        inputs = models.BlueprintInputs(blueprint, {"use_blueprint": {"path": "systemair/bathroom_boost.yaml", "input": {}}})
        with self.assertRaises(models.MissingInput):
            inputs.validate()


class BlueprintTemplateBehaviourTest(unittest.IsolatedAsyncioTestCase):
    """Render the decision templates against fake states."""

    async def asyncSetUp(self) -> None:
        """Create a bare Home Assistant core."""
        self._tmp = tempfile.TemporaryDirectory()
        self.hass = HomeAssistant(self._tmp.name)
        self.hass.config.config_dir = self._tmp.name

    async def asyncTearDown(self) -> None:
        """Stop the core and remove the temporary config directory."""
        await self.hass.async_stop(force=True)
        self._tmp.cleanup()

    def _render(self, source: str, **variables: object) -> str:
        return template_helper.Template(source, self.hass).async_render(variables, parse_result=False).strip()

    async def test_filter_days_from_any_unit(self) -> None:
        raw = load_yaml(str(BLUEPRINT_DIR / "filter_reminder.yaml"))
        trigger_template = raw["trigger"][0]["value_template"]
        for state, unit, expected in (
            ("10", "d", "True"),
            ("20", "d", "False"),
            ("0", "d", "False"),
            ("432000", "s", "True"),
            ("12", "h", "True"),
        ):
            with self.subTest(state=state, unit=unit):
                self.hass.states.async_set("sensor.filter", state, {"unit_of_measurement": unit})
                result = self._render(trigger_template, filter_sensor="sensor.filter", days_left=14)
                self.assertEqual(result, expected)

    async def test_alarm_raised_and_cleared(self) -> None:
        raw = load_yaml(str(BLUEPRINT_DIR / "alarm_notification.yaml"))
        raised_tpl, cleared_tpl = raw["variables"]["raised"], raw["variables"]["cleared"]
        cases = (
            ("Inactive", "Active", "True", "False"),
            ("Active", "Inactive", "False", "True"),
            ("0", "1", "True", "False"),
            ("2", "1", "False", "True"),
            ("Inactive", "Waiting", "False", "False"),
        )
        for old, new, raised, cleared in cases:
            with self.subTest(old=old, new=new):
                self.assertEqual(self._render(raised_tpl, old=old, new=new), raised)
                self.assertEqual(self._render(cleared_tpl, old=old, new=new), cleared)

    async def test_night_window_wraps_midnight(self) -> None:
        raw = load_yaml(str(BLUEPRINT_DIR / "night_quiet.yaml"))
        in_night = raw["action"][0]["variables"]["in_night"]
        for now, expected in (("23:00:00", "True"), ("03:00:00", "True"), ("12:00:00", "False")):
            with self.subTest(now=now):
                self.assertEqual(
                    self._render(
                        in_night.replace("now().strftime('%H:%M:%S')", f"'{now}'"), t=now, night_start="22:00:00", night_end="06:30:00"
                    ),
                    expected,
                )

    async def test_nobody_home(self) -> None:
        raw = load_yaml(str(BLUEPRINT_DIR / "away_and_back.yaml"))
        nobody = raw["variables"]["nobody_home"]
        self.hass.states.async_set("person.a", "not_home")
        self.hass.states.async_set("person.b", "home")
        self.assertEqual(self._render(nobody, people=["person.a", "person.b"]), "False")
        self.hass.states.async_set("person.b", "not_home")
        self.assertEqual(self._render(nobody, people=["person.a", "person.b"]), "True")


class FireplaceLevelsTest(unittest.TestCase):
    """The Fireplace boost only offers levels the unit accepts for that mode."""

    def test_boost_levels_within_register_ranges(self) -> None:
        raw = load_yaml(str(BLUEPRINT_DIR / "fireplace_levels_boost.yaml"))
        supply_options = {o["value"] for o in raw["blueprint"]["input"]["boost_supply"]["selector"]["select"]["options"]}
        extract_options = {o["value"] for o in raw["blueprint"]["input"]["boost_extract"]["selector"]["select"]["options"]}
        self.assertEqual(supply_options, {"normal", "high", "maximum"})
        self.assertEqual(extract_options, {"minimum", "low", "normal"})
