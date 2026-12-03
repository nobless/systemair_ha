"""Tests for linking a Modbus entry to the IAM on the network."""

# ruff: noqa: D102, PT009, SLF001

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from custom_components.systemair import _apply_linked_iam
from custom_components.systemair.api import SystemairApiClientCommunicationError, SystemairApiClientNotFoundError
from custom_components.systemair.config_flow import SystemairVSRConfigFlow
from custom_components.systemair.const import (
    API_TYPE_MODBUS_SERIAL,
    API_TYPE_MODBUS_TCP,
    API_TYPE_MODBUS_WEBAPI,
    CONF_IAM_ADDRESS,
    CONF_IAM_MAC,
)

MAC = "00:1a:2b:3c:4d:5e"


def _flow_with_menu(menu: object = None, error: Exception | None = None) -> tuple[SystemairVSRConfigFlow, MagicMock]:
    flow = SystemairVSRConfigFlow()
    flow.hass = MagicMock()
    client = MagicMock()
    client.async_get_endpoint = AsyncMock(return_value=menu, side_effect=error)
    return flow, client


class ResolveIamTest(unittest.IsolatedAsyncioTestCase):
    """The IAM fields are checked and normalized before they are stored."""

    async def _resolve(self, user_input: dict, menu: object = None, error: Exception | None = None) -> tuple[dict, dict, MagicMock]:
        flow, client = _flow_with_menu(menu, error)
        errors: dict[str, str] = {}
        with (
            patch("custom_components.systemair.config_flow.SystemairWebApiClient", return_value=client) as factory,
            patch("custom_components.systemair.config_flow.async_get_clientsession"),
        ):
            result = await flow._async_resolve_iam(user_input, errors)
        return result, errors, factory

    async def test_nothing_given(self) -> None:
        result, errors, factory = await self._resolve({})
        self.assertEqual(result, {CONF_IAM_ADDRESS: None, CONF_IAM_MAC: None})
        self.assertEqual(errors, {})
        factory.assert_not_called()

    async def test_typed_mac_is_normalized(self) -> None:
        result, errors, factory = await self._resolve({CONF_IAM_MAC: " 00-1A-2B-3C-4D-5E "})
        self.assertEqual(result, {CONF_IAM_ADDRESS: None, CONF_IAM_MAC: MAC})
        self.assertEqual(errors, {})
        factory.assert_not_called()

    async def test_invalid_mac(self) -> None:
        result, errors, _ = await self._resolve({CONF_IAM_MAC: "not a mac"})
        self.assertEqual(result, {})
        self.assertEqual(errors, {CONF_IAM_MAC: "invalid_mac"})

    async def test_mac_read_from_iam(self) -> None:
        result, errors, _ = await self._resolve({CONF_IAM_ADDRESS: " 10.0.0.42 "}, menu={"mac": "001A2B3C4D5E"})
        self.assertEqual(result, {CONF_IAM_ADDRESS: "10.0.0.42", CONF_IAM_MAC: MAC})
        self.assertEqual(errors, {})

    async def test_iam_unreachable(self) -> None:
        result, errors, _ = await self._resolve({CONF_IAM_ADDRESS: "10.0.0.42"}, error=SystemairApiClientCommunicationError("down"))
        self.assertEqual(result, {})
        self.assertEqual(errors, {CONF_IAM_ADDRESS: "iam_unreachable"})

    async def test_iam_without_mac(self) -> None:
        result, errors, _ = await self._resolve({CONF_IAM_ADDRESS: "10.0.0.42"}, menu={"other": 1})
        self.assertEqual(result, {})
        self.assertEqual(errors, {CONF_IAM_MAC: "iam_mac_not_shared"})

    async def test_older_iam_asks_for_the_mac(self) -> None:
        result, errors, _ = await self._resolve({CONF_IAM_ADDRESS: "10.0.0.42"}, error=SystemairApiClientNotFoundError("404"))
        self.assertEqual(result, {})
        self.assertEqual(errors, {CONF_IAM_MAC: "iam_mac_not_shared"})

    async def test_older_iam_uses_the_typed_mac(self) -> None:
        user_input = {CONF_IAM_ADDRESS: "10.0.0.42", CONF_IAM_MAC: "00-1A-2B-3C-4D-5E"}
        result, errors, _ = await self._resolve(user_input, error=SystemairApiClientNotFoundError("404"))
        self.assertEqual(result, {CONF_IAM_ADDRESS: "10.0.0.42", CONF_IAM_MAC: MAC})
        self.assertEqual(errors, {})

    async def test_unreachable_iam_is_an_error_even_with_a_typed_mac(self) -> None:
        user_input = {CONF_IAM_ADDRESS: "10.0.0.42", CONF_IAM_MAC: MAC}
        result, errors, _ = await self._resolve(user_input, error=SystemairApiClientCommunicationError("down"))
        self.assertEqual(result, {})
        self.assertEqual(errors, {CONF_IAM_ADDRESS: "iam_unreachable"})

    async def test_typed_mac_must_match_iam(self) -> None:
        result, errors, _ = await self._resolve({CONF_IAM_ADDRESS: "10.0.0.42", CONF_IAM_MAC: "00:1a:2b:3c:4d:ff"}, menu={"mac": MAC})
        self.assertEqual(result, {})
        self.assertEqual(errors, {CONF_IAM_MAC: "iam_mac_mismatch"})


class DhcpLinkedIamTest(unittest.IsolatedAsyncioTestCase):
    """DHCP keeps the address of a linked IAM current."""

    def _flow(self, entry_data: dict) -> tuple[SystemairVSRConfigFlow, SimpleNamespace]:
        flow = SystemairVSRConfigFlow()
        flow.hass = MagicMock()
        entry = SimpleNamespace(entry_id="abc", data=entry_data)
        flow._async_current_entries = MagicMock(return_value=[entry])
        flow.async_set_unique_id = AsyncMock()
        return flow, entry

    async def test_new_address_is_stored(self) -> None:
        flow, entry = self._flow({CONF_IAM_ADDRESS: "10.0.0.5", CONF_IAM_MAC: MAC})
        result = await flow.async_step_dhcp(DhcpServiceInfo(ip="10.0.0.42", hostname="iam", macaddress="001a2b3c4d5e"))

        self.assertEqual(result["reason"], "already_configured")
        flow.hass.config_entries.async_update_entry.assert_called_once_with(entry, data={CONF_IAM_ADDRESS: "10.0.0.42", CONF_IAM_MAC: MAC})
        flow.hass.config_entries.async_schedule_reload.assert_called_once_with("abc")
        flow.async_set_unique_id.assert_not_awaited()

    async def test_mac_only_link_is_left_alone(self) -> None:
        flow, _ = self._flow({CONF_IAM_MAC: MAC})
        result = await flow.async_step_dhcp(DhcpServiceInfo(ip="10.0.0.42", hostname="iam", macaddress="001a2b3c4d5e"))

        self.assertEqual(result["reason"], "already_configured")
        flow.hass.config_entries.async_update_entry.assert_not_called()

    async def test_same_address_is_not_rewritten(self) -> None:
        flow, _ = self._flow({CONF_IAM_ADDRESS: "10.0.0.42", CONF_IAM_MAC: MAC})
        result = await flow.async_step_dhcp(DhcpServiceInfo(ip="10.0.0.42", hostname="iam", macaddress="001a2b3c4d5e"))

        self.assertEqual(result["reason"], "already_configured")
        flow.hass.config_entries.async_update_entry.assert_not_called()
        flow.hass.config_entries.async_schedule_reload.assert_not_called()


class ApplyLinkedIamTest(unittest.TestCase):
    """The linked IAM's MAC and page are put on the Modbus device."""

    def _entry(self, api_type: str, data: dict) -> SimpleNamespace:
        runtime = SimpleNamespace(api_type=api_type, mac_address=None, configuration_url=None)
        return SimpleNamespace(data=data, runtime_data=runtime)

    def test_modbus_entries_use_the_iam(self) -> None:
        for api_type in (API_TYPE_MODBUS_TCP, API_TYPE_MODBUS_SERIAL):
            entry = self._entry(api_type, {CONF_IAM_ADDRESS: "10.0.0.42", CONF_IAM_MAC: MAC})
            _apply_linked_iam(entry)
            self.assertEqual(entry.runtime_data.mac_address, MAC)
            self.assertEqual(entry.runtime_data.configuration_url, "http://10.0.0.42")

    def test_mac_only(self) -> None:
        entry = self._entry(API_TYPE_MODBUS_SERIAL, {CONF_IAM_MAC: MAC})
        _apply_linked_iam(entry)
        self.assertEqual(entry.runtime_data.mac_address, MAC)
        self.assertIsNone(entry.runtime_data.configuration_url)

    def test_web_api_entries_are_untouched(self) -> None:
        entry = self._entry(API_TYPE_MODBUS_WEBAPI, {CONF_IAM_MAC: MAC})
        entry.runtime_data.mac_address = "aa:bb:cc:dd:ee:ff"
        _apply_linked_iam(entry)
        self.assertEqual(entry.runtime_data.mac_address, "aa:bb:cc:dd:ee:ff")


if __name__ == "__main__":
    unittest.main()
