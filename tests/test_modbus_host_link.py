"""Tests for linking a Modbus entry to the Modbus host (gateway or network RS485 adapter)."""

# ruff: noqa: D102, PT009, SLF001

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from custom_components.systemair import _apply_linked_iam
from custom_components.systemair.config_flow import SystemairVSRConfigFlow, _resolve_host_mac
from custom_components.systemair.const import (
    API_TYPE_MODBUS_SERIAL,
    API_TYPE_MODBUS_TCP,
    CONF_API_TYPE,
    CONF_IAM_ADDRESS,
    CONF_IAM_MAC,
    CONF_MODBUS_HOST_MAC,
)
from custom_components.systemair.entity import SystemairEntity

HOST_MAC = "aa:bb:cc:dd:ee:01"
IAM_MAC = "00:1a:2b:3c:4d:5e"


class ResolveHostMacTest(unittest.TestCase):
    """The Modbus host MAC is checked and normalized before it is stored."""

    def test_nothing_given(self) -> None:
        errors: dict[str, str] = {}
        self.assertEqual(_resolve_host_mac({}, errors), {CONF_MODBUS_HOST_MAC: None})
        self.assertEqual(_resolve_host_mac({CONF_MODBUS_HOST_MAC: "  "}, errors), {CONF_MODBUS_HOST_MAC: None})
        self.assertEqual(errors, {})

    def test_typed_mac_is_normalized(self) -> None:
        errors: dict[str, str] = {}
        self.assertEqual(_resolve_host_mac({CONF_MODBUS_HOST_MAC: " AA-BB-CC-DD-EE-01 "}, errors), {CONF_MODBUS_HOST_MAC: HOST_MAC})
        self.assertEqual(errors, {})

    def test_invalid_mac(self) -> None:
        errors: dict[str, str] = {}
        self.assertEqual(_resolve_host_mac({CONF_MODBUS_HOST_MAC: "gateway"}, errors), {})
        self.assertEqual(errors, {CONF_MODBUS_HOST_MAC: "invalid_mac"})


class ApplyLinkedHostTest(unittest.TestCase):
    """The Modbus host's MAC is put on the runtime data of Modbus entries."""

    def test_modbus_entries_use_the_host_mac(self) -> None:
        for api_type in (API_TYPE_MODBUS_TCP, API_TYPE_MODBUS_SERIAL):
            runtime = SimpleNamespace(api_type=api_type, mac_address=None, modbus_host_mac=None, configuration_url=None)
            entry = SimpleNamespace(data={CONF_MODBUS_HOST_MAC: HOST_MAC, CONF_IAM_MAC: IAM_MAC}, runtime_data=runtime)
            _apply_linked_iam(entry)
            self.assertEqual(runtime.modbus_host_mac, HOST_MAC)
            self.assertEqual(runtime.mac_address, IAM_MAC)


class DeviceConnectionsTest(unittest.TestCase):
    """Both the IAM's and the Modbus host's MAC become device connections."""

    def _connections(self, mac_address: str | None, modbus_host_mac: str | None) -> set | None:
        runtime = SimpleNamespace(
            model="VSR 300",
            mb_model=None,
            mb_hw_version=None,
            mb_sw_version=None,
            serial_number=None,
            detected_model=None,
            configuration_url=None,
            mac_address=mac_address,
            modbus_host_mac=modbus_host_mac,
        )
        coordinator = MagicMock()
        coordinator.config_entry = SimpleNamespace(
            domain="systemair", entry_id="abc", data={CONF_API_TYPE: API_TYPE_MODBUS_TCP}, runtime_data=runtime
        )
        return SystemairEntity(coordinator).device_info.get("connections")

    def test_iam_and_host(self) -> None:
        self.assertEqual(
            self._connections(IAM_MAC, HOST_MAC),
            {(CONNECTION_NETWORK_MAC, IAM_MAC), (CONNECTION_NETWORK_MAC, HOST_MAC)},
        )

    def test_host_only(self) -> None:
        self.assertEqual(self._connections(None, HOST_MAC), {(CONNECTION_NETWORK_MAC, HOST_MAC)})

    def test_same_mac_is_one_connection(self) -> None:
        self.assertEqual(self._connections(HOST_MAC, HOST_MAC), {(CONNECTION_NETWORK_MAC, HOST_MAC)})

    def test_none(self) -> None:
        self.assertIsNone(self._connections(None, None))


class DhcpModbusHostTest(unittest.IsolatedAsyncioTestCase):
    """DHCP keeps the address of a Modbus TCP host current."""

    def _flow(self, entry_data: dict) -> tuple[SystemairVSRConfigFlow, SimpleNamespace]:
        flow = SystemairVSRConfigFlow()
        flow.hass = MagicMock()
        flow.hass.config_entries.async_entry_for_domain_unique_id.return_value = None
        entry = SimpleNamespace(entry_id="abc", data=entry_data)
        flow._async_current_entries = MagicMock(return_value=[entry])
        flow.async_set_unique_id = AsyncMock()
        return flow, entry

    async def _discover(self, flow: SystemairVSRConfigFlow, ip: str = "10.0.0.42") -> dict:
        return await flow.async_step_dhcp(DhcpServiceInfo(ip=ip, hostname="gw", macaddress="aabbccddee01"))

    async def test_tcp_host_follows_new_address(self) -> None:
        data = {CONF_API_TYPE: API_TYPE_MODBUS_TCP, CONF_HOST: "10.0.0.5", CONF_PORT: 502, CONF_MODBUS_HOST_MAC: HOST_MAC}
        flow, entry = self._flow(data)
        result = await self._discover(flow)

        self.assertEqual(result["reason"], "already_configured")
        flow.hass.config_entries.async_update_entry.assert_called_once_with(
            entry, unique_id="10.0.0.42:502", data={**data, CONF_HOST: "10.0.0.42"}
        )
        flow.hass.config_entries.async_schedule_reload.assert_called_once_with("abc")
        flow.async_set_unique_id.assert_not_awaited()

    async def test_host_name_is_left_alone(self) -> None:
        data = {CONF_API_TYPE: API_TYPE_MODBUS_TCP, CONF_HOST: "gateway.local", CONF_PORT: 502, CONF_MODBUS_HOST_MAC: HOST_MAC}
        flow, _ = self._flow(data)
        result = await self._discover(flow)

        self.assertEqual(result["reason"], "already_configured")
        flow.hass.config_entries.async_update_entry.assert_not_called()

    async def test_same_address_is_not_rewritten(self) -> None:
        flow, _ = self._flow({CONF_API_TYPE: API_TYPE_MODBUS_TCP, CONF_HOST: "10.0.0.42", CONF_PORT: 502, CONF_MODBUS_HOST_MAC: HOST_MAC})
        await self._discover(flow)
        flow.hass.config_entries.async_update_entry.assert_not_called()

    async def test_serial_entry_is_left_alone(self) -> None:
        flow, _ = self._flow({CONF_API_TYPE: API_TYPE_MODBUS_SERIAL, CONF_MODBUS_HOST_MAC: HOST_MAC})
        result = await self._discover(flow)

        self.assertEqual(result["reason"], "already_configured")
        flow.hass.config_entries.async_update_entry.assert_not_called()

    async def test_address_taken_by_another_entry(self) -> None:
        flow, _ = self._flow({CONF_API_TYPE: API_TYPE_MODBUS_TCP, CONF_HOST: "10.0.0.5", CONF_PORT: 502, CONF_MODBUS_HOST_MAC: HOST_MAC})
        flow.hass.config_entries.async_entry_for_domain_unique_id.return_value = object()
        await self._discover(flow)
        flow.hass.config_entries.async_update_entry.assert_not_called()

    async def test_iam_and_host_on_same_entry(self) -> None:
        data = {CONF_API_TYPE: API_TYPE_MODBUS_TCP, CONF_HOST: "10.0.0.5", CONF_PORT: 502}
        flow, _ = self._flow({**data, CONF_IAM_ADDRESS: "10.0.0.5", CONF_IAM_MAC: HOST_MAC, CONF_MODBUS_HOST_MAC: HOST_MAC})
        result = await self._discover(flow)

        self.assertEqual(result["reason"], "already_configured")
        self.assertEqual(flow.hass.config_entries.async_update_entry.call_count, 2)


if __name__ == "__main__":
    unittest.main()
