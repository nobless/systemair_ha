"""Entity icons come from icons.json, keyed by translation key."""

# ruff: noqa: PT009

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

COMPONENT = Path(__file__).parent.parent / "custom_components" / "systemair"
ICON_PATTERN = re.compile(r"^mdi:[a-z0-9]+(-[a-z0-9]+)*$")
# These keep the icon of their device class.
DEVICE_CLASS_ICONS = {("sensor", "co2_level"), ("sensor", "total_power"), ("sensor", "total_energy")}


def _icon_values(node: object) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [icon for value in node.values() for icon in _icon_values(value)]
    return []


class IconTranslationTest(unittest.TestCase):
    """icons.json covers every translated entity and is the only icon source."""

    def setUp(self) -> None:
        """Load icons and English translations."""
        self.icons = json.loads((COMPONENT / "icons.json").read_text(encoding="utf-8"))["entity"]
        self.translations = json.loads((COMPONENT / "translations" / "en.json").read_text(encoding="utf-8"))["entity"]

    def test_every_translated_entity_has_an_icon(self) -> None:
        """Each entity translation key has an icon entry unless it uses its device class icon."""
        missing = [
            f"{platform}.{key}"
            for platform, entries in self.translations.items()
            for key in entries
            if key not in self.icons.get(platform, {}) and (platform, key) not in DEVICE_CLASS_ICONS
        ]
        self.assertEqual(missing, [])

    def test_icons_only_reference_translated_entities(self) -> None:
        """No icon entry is orphaned from a translation key."""
        orphaned = [
            f"{platform}.{key}"
            for platform, entries in self.icons.items()
            for key in entries
            if key not in self.translations.get(platform, {})
        ]
        self.assertEqual(orphaned, [])

    def test_icon_values_are_mdi_names(self) -> None:
        """Every icon is a well-formed mdi: name."""
        bad = [icon for icon in _icon_values(self.icons) if not ICON_PATTERN.match(icon)]
        self.assertEqual(bad, [])

    def test_entity_descriptions_do_not_hardcode_icons(self) -> None:
        """Hard-coded icons would override icons.json, so platforms must not set them."""
        offenders = [
            path.name
            for path in (*COMPONENT.glob("*.py"), *(COMPONENT / "profiles").glob("*.py"))
            if re.search(r'\bicon="mdi:|_attr_icon\s*=', path.read_text(encoding="utf-8"))
        ]
        self.assertEqual(offenders, [])
