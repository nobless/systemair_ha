"""Coverage for the Home Assistant 2026.12 modernization: migration, discovery, reconfigure, diagnostics and repairs."""

# ruff: noqa: D102, PT009, PT027, SLF001

from __future__ import annotations

import json
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.const import CONF_HOST, CONF_IP_ADDRESS, CONF_PASSWORD, CONF_PORT
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.helpers.update_coordinator import UpdateFailed, UpdateFailedUnreachable

from custom_components.systemair import _async_identify_save_model, async_migrate_entry, async_setup_entry
from custom_components.systemair.api import ModbusConnectionError, SystemairApiClientCommunicationError, SystemairApiClientError
from custom_components.systemair.config_flow import SystemairVSRConfigFlow
from custom_components.systemair.const import (
    API_TYPE_HOMESOLUTION,
    API_TYPE_MODBUS_SERIAL,
    API_TYPE_MODBUS_TCP,
    API_TYPE_MODBUS_WEBAPI,
    CONF_API_TYPE,
    CONF_BAUDRATE,
    CONF_BYTESIZE,
    CONF_DEVICE_PROFILE,
    CONF_FRAMING,
    CONF_IAM_ADDRESS,
    CONF_IAM_MAC,
    CONF_MODBUS_HOST_MAC,
    CONF_PARITY,
    CONF_SERIAL_PORT,
    CONF_SLAVE_ID,
    CONF_STOPBITS,
    FRAMING_RTU_OVER_TCP,
    device_mac,
)
from custom_components.systemair.coordinator import _update_failed
from custom_components.systemair.diagnostics import async_get_config_entry_diagnostics
from custom_components.systemair.entity import SystemairEntity
from custom_components.systemair.profiles import DEVICE_PROFILE_SAVE

INTEGRATION_DIR = Path("custom_components/systemair")


def _entry(**kwargs: object) -> SimpleNamespace:
    defaults = {
        "entry_id": "entry1",
        "domain": "systemair",
        "title": "VSR 300",
        "version": 1,
        "minor_version": 1,
        "unique_id": None,
        "data": {},
        "options": {},
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _hass(existing: object | None = None) -> MagicMock:
    hass = MagicMock()
    hass.config_entries.async_entry_for_domain_unique_id.return_value = existing
    return hass


class DeviceMacTest(unittest.TestCase):
    """MAC addresses are normalized to Home Assistant's format."""

    def test_formats(self) -> None:
        self.assertEqual(device_mac("00:1A:2B:3C:4D:5E"), "00:1a:2b:3c:4d:5e")
        self.assertEqual(device_mac("001A2B3C4D5E"), "00:1a:2b:3c:4d:5e")
        self.assertEqual(device_mac("00-1a-2b-3c-4d-5e"), "00:1a:2b:3c:4d:5e")

    def test_rejects_non_macs(self) -> None:
        for value in (None, "", "Unknown", "192.168.1.5:502"):
            self.assertIsNone(device_mac(value))


class MigrationTest(unittest.IsolatedAsyncioTestCase):
    """Version 1.1 entries migrate to 1.2."""

    async def test_webapi_unique_id_is_normalized(self) -> None:
        hass = _hass()
        entry = _entry(unique_id="00:1A:2B:3C:4D:5E", data={CONF_API_TYPE: API_TYPE_MODBUS_WEBAPI})
        await async_migrate_entry(hass, entry)
        hass.config_entries.async_update_entry.assert_called_once_with(entry, unique_id="00:1a:2b:3c:4d:5e", minor_version=2)

    async def test_collision_keeps_old_unique_id(self) -> None:
        hass = _hass(existing=object())
        entry = _entry(unique_id="00:1A:2B:3C:4D:5E", data={CONF_API_TYPE: API_TYPE_MODBUS_WEBAPI})
        await async_migrate_entry(hass, entry)
        hass.config_entries.async_update_entry.assert_called_once_with(entry, unique_id="00:1A:2B:3C:4D:5E", minor_version=2)

    async def test_modbus_tcp_unique_id_is_untouched(self) -> None:
        hass = _hass()
        entry = _entry(unique_id="192.168.1.5:502", data={CONF_API_TYPE: API_TYPE_MODBUS_TCP})
        await async_migrate_entry(hass, entry)
        hass.config_entries.async_update_entry.assert_called_once_with(entry, unique_id="192.168.1.5:502", minor_version=2)

    async def test_newer_version_is_refused(self) -> None:
        with self.assertRaises(ConfigEntryError):
            await async_migrate_entry(_hass(), _entry(version=2))


class SetupErrorTest(unittest.IsolatedAsyncioTestCase):
    """Setup failures raise translated errors instead of returning False."""

    async def test_unknown_profile(self) -> None:
        entry = _entry(data={CONF_API_TYPE: API_TYPE_MODBUS_TCP, CONF_DEVICE_PROFILE: "nope"})
        with self.assertRaises(ConfigEntryError) as ctx:
            await async_setup_entry(MagicMock(), entry)
        self.assertEqual(ctx.exception.translation_key, "unknown_profile")

    async def test_profile_without_connection_mode(self) -> None:
        profile = SimpleNamespace(profile_id="legacy", supported_api_types=(API_TYPE_MODBUS_TCP,))
        entry = _entry(data={CONF_API_TYPE: API_TYPE_HOMESOLUTION, CONF_DEVICE_PROFILE: "legacy"})
        with patch("custom_components.systemair.get_device_profile", return_value=profile), self.assertRaises(ConfigEntryError) as ctx:
            await async_setup_entry(MagicMock(), entry)
        self.assertEqual(ctx.exception.translation_key, "profile_not_supported")


class UpdateFailedTest(unittest.TestCase):
    """Connection problems are reported as unreachable, other errors as plain failures."""

    def test_mapping(self) -> None:
        self.assertIsInstance(_update_failed(ModbusConnectionError("x")), UpdateFailedUnreachable)
        self.assertIsInstance(_update_failed(SystemairApiClientCommunicationError("x")), UpdateFailedUnreachable)
        self.assertIsInstance(_update_failed(TimeoutError()), UpdateFailedUnreachable)
        error = _update_failed(SystemairApiClientError("x"))
        self.assertIsInstance(error, UpdateFailed)
        self.assertNotIsInstance(error, UpdateFailedUnreachable)


def _coordinator_stub(runtime_data: SimpleNamespace) -> SimpleNamespace:
    entry = _entry(data={CONF_API_TYPE: API_TYPE_MODBUS_WEBAPI}, runtime_data=runtime_data)
    return SimpleNamespace(config_entry=entry)


def _runtime_data(**kwargs: object) -> SimpleNamespace:
    defaults = {
        "model": "VSR 300",
        "mb_model": None,
        "mb_hw_version": None,
        "mb_sw_version": None,
        "iam_sw_version": None,
        "serial_number": None,
        "configuration_url": None,
        "detected_model": None,
        "mac_address": None,
        "modbus_host_mac": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


class DeviceConnectionTest(unittest.TestCase):
    """The Web API MAC becomes a device connection."""

    def _device_info(self, runtime_data: SimpleNamespace) -> object:
        with patch("custom_components.systemair.entity.CoordinatorEntity.__init__", return_value=None):
            return SystemairEntity(_coordinator_stub(runtime_data))._attr_device_info

    def test_mac_connection(self) -> None:
        info = self._device_info(_runtime_data(mac_address="00:1A:2B:3C:4D:5E"))
        self.assertEqual(info.connections, {(CONNECTION_NETWORK_MAC, "00:1a:2b:3c:4d:5e")})
        self.assertEqual(info.manufacturer, "Systemair")

    def test_unknown_mac_adds_no_connection(self) -> None:
        info = self._device_info(_runtime_data(mac_address="Unknown"))
        self.assertNotIn("connections", info.as_dict())


def _reconfigure_flow(entry: SimpleNamespace) -> SystemairVSRConfigFlow:
    flow = SystemairVSRConfigFlow()
    flow.hass = MagicMock()
    flow._get_reconfigure_entry = MagicMock(return_value=entry)
    flow.async_set_unique_id = AsyncMock()
    flow._abort_if_unique_id_configured = MagicMock()
    flow._abort_if_unique_id_mismatch = MagicMock()
    flow.async_update_reload_and_abort = MagicMock(return_value={"type": "abort", "reason": "reconfigure_successful"})
    return flow


class ReconfigureTest(unittest.IsolatedAsyncioTestCase):
    """Connection settings can be changed without removing the entry."""

    async def test_tcp_new_host_updates_unique_id(self) -> None:
        entry = _entry(
            unique_id="10.0.0.1:502",
            data={CONF_API_TYPE: API_TYPE_MODBUS_TCP, CONF_HOST: "10.0.0.1", CONF_PORT: 502, CONF_DEVICE_PROFILE: DEVICE_PROFILE_SAVE},
        )
        flow = _reconfigure_flow(entry)
        flow._validate_modbus_tcp_connection = AsyncMock()
        user_input = {CONF_HOST: "10.0.0.2", CONF_PORT: 502, CONF_SLAVE_ID: 1, CONF_FRAMING: FRAMING_RTU_OVER_TCP}

        await flow.async_step_reconfigure_modbus_tcp(user_input)

        validated = flow._validate_modbus_tcp_connection.await_args.args[0]
        self.assertEqual(validated[CONF_DEVICE_PROFILE], DEVICE_PROFILE_SAVE)
        self.assertEqual(validated[CONF_HOST], "10.0.0.2")
        flow.async_set_unique_id.assert_awaited_once_with("10.0.0.2:502")
        flow._abort_if_unique_id_configured.assert_called_once()
        flow.async_update_reload_and_abort.assert_called_once_with(
            entry,
            unique_id="10.0.0.2:502",
            data_updates={**user_input, **dict.fromkeys((CONF_IAM_ADDRESS, CONF_IAM_MAC, CONF_MODBUS_HOST_MAC))},
        )

    async def test_tcp_same_host_skips_duplicate_check(self) -> None:
        entry = _entry(unique_id="10.0.0.1:502", data={CONF_API_TYPE: API_TYPE_MODBUS_TCP, CONF_DEVICE_PROFILE: DEVICE_PROFILE_SAVE})
        flow = _reconfigure_flow(entry)
        flow._validate_modbus_tcp_connection = AsyncMock()

        await flow.async_step_reconfigure_modbus_tcp({CONF_HOST: "10.0.0.1", CONF_PORT: 502, CONF_SLAVE_ID: 2, CONF_FRAMING: "tcp"})

        flow._abort_if_unique_id_configured.assert_not_called()
        flow.async_update_reload_and_abort.assert_called_once()

    async def test_tcp_connection_failure_shows_error(self) -> None:
        entry = _entry(unique_id="10.0.0.1:502", data={CONF_API_TYPE: API_TYPE_MODBUS_TCP, CONF_DEVICE_PROFILE: DEVICE_PROFILE_SAVE})
        flow = _reconfigure_flow(entry)
        flow._validate_modbus_tcp_connection = AsyncMock(side_effect=ModbusConnectionError("down"))

        result = await flow.async_step_reconfigure_modbus_tcp(
            {CONF_HOST: "10.0.0.9", CONF_PORT: 502, CONF_SLAVE_ID: 1, CONF_FRAMING: "tcp"}
        )

        self.assertEqual(result["errors"], {"base": "cannot_connect"})
        flow.async_update_reload_and_abort.assert_not_called()

    async def test_serial_stores_normalized_values(self) -> None:
        entry = _entry(
            unique_id="serial_/dev/ttyUSB0", data={CONF_API_TYPE: API_TYPE_MODBUS_SERIAL, CONF_DEVICE_PROFILE: DEVICE_PROFILE_SAVE}
        )
        flow = _reconfigure_flow(entry)
        flow._validate_serial_connection = AsyncMock()
        user_input = {
            CONF_SERIAL_PORT: "/dev/ttyUSB1",
            CONF_BAUDRATE: "19200",
            CONF_BYTESIZE: "8 bits",
            CONF_PARITY: "Even",
            CONF_STOPBITS: "2",
            CONF_SLAVE_ID: 3,
        }

        await flow.async_step_reconfigure_modbus_serial(user_input)

        flow.async_update_reload_and_abort.assert_called_once_with(
            entry,
            unique_id="serial_/dev/ttyUSB1",
            data_updates={
                CONF_SERIAL_PORT: "/dev/ttyUSB1",
                CONF_BAUDRATE: 19200,
                CONF_BYTESIZE: 8,
                CONF_PARITY: "E",
                CONF_STOPBITS: 2,
                CONF_SLAVE_ID: 3,
                CONF_IAM_ADDRESS: None,
                CONF_IAM_MAC: None,
                CONF_MODBUS_HOST_MAC: None,
            },
        )

    async def test_serial_form_shows_stored_values_as_labels(self) -> None:
        entry = _entry(
            unique_id="serial_/dev/ttyUSB0",
            data={
                CONF_API_TYPE: API_TYPE_MODBUS_SERIAL,
                CONF_SERIAL_PORT: "/dev/ttyUSB0",
                CONF_BAUDRATE: 9600,
                CONF_BYTESIZE: 7,
                CONF_PARITY: "O",
                CONF_STOPBITS: 2,
                CONF_SLAVE_ID: 4,
            },
        )
        flow = _reconfigure_flow(entry)
        flow.async_show_form = MagicMock(return_value={"type": "form"})

        await flow.async_step_reconfigure_modbus_serial()

        schema = flow.async_show_form.call_args.kwargs["data_schema"].schema
        defaults = {str(key): key.default() for key in schema if callable(key.default)}
        self.assertEqual(defaults[CONF_BAUDRATE], "9600")
        self.assertEqual(defaults[CONF_BYTESIZE], "7 bits")
        self.assertEqual(defaults[CONF_PARITY], "Odd")
        self.assertEqual(defaults[CONF_STOPBITS], "2")
        self.assertEqual(defaults[CONF_SLAVE_ID], 4)

    async def test_webapi_keeps_password_and_checks_device(self) -> None:
        entry = _entry(
            unique_id="00:1a:2b:3c:4d:5e",
            data={CONF_API_TYPE: API_TYPE_MODBUS_WEBAPI, CONF_IP_ADDRESS: "10.0.0.1", CONF_PASSWORD: "secret"},
        )
        flow = _reconfigure_flow(entry)
        flow._webapi_status = AsyncMock(return_value={"configured": True})
        flow._validate_webapi_connection = AsyncMock(return_value={"mac_address": "00:1A:2B:3C:4D:5E", "model": "VSR 300"})

        await flow.async_step_reconfigure_modbus_webapi({CONF_IP_ADDRESS: " 10.0.0.7 "})

        self.assertEqual(flow._validate_webapi_connection.await_args.args[0][CONF_PASSWORD], "secret")
        flow.async_set_unique_id.assert_awaited_once_with("00:1a:2b:3c:4d:5e")
        flow._abort_if_unique_id_mismatch.assert_called_once_with(reason="wrong_device")
        flow.async_update_reload_and_abort.assert_called_once_with(
            entry, data_updates={CONF_IP_ADDRESS: "10.0.0.7", CONF_PASSWORD: "secret"}
        )

    async def test_homesolution_is_not_reconfigurable(self) -> None:
        flow = _reconfigure_flow(_entry(data={CONF_API_TYPE: API_TYPE_HOMESOLUTION}))
        flow.async_abort = MagicMock(return_value={"type": "abort"})
        await flow.async_step_reconfigure()
        flow.async_abort.assert_called_once_with(reason="reconfigure_not_supported")


class DhcpTest(unittest.IsolatedAsyncioTestCase):
    """DHCP discovery keeps the IP address of a Web API entry current."""

    def _info(self) -> DhcpServiceInfo:
        return DhcpServiceInfo(ip="10.0.0.42", hostname="iam", macaddress="001a2b3c4d5e")

    async def test_known_unit_updates_ip(self) -> None:
        flow = SystemairVSRConfigFlow()
        flow._async_current_entries = MagicMock(return_value=[])
        flow.async_set_unique_id = AsyncMock()
        flow._abort_if_unique_id_configured = MagicMock(side_effect=AbortFlow("already_configured"))

        with self.assertRaises(AbortFlow):
            await flow.async_step_dhcp(self._info())

        flow.async_set_unique_id.assert_awaited_once_with("00:1a:2b:3c:4d:5e")
        flow._abort_if_unique_id_configured.assert_called_once_with(updates={CONF_IP_ADDRESS: "10.0.0.42"})

    async def test_new_unit_prefills_ip(self) -> None:
        flow = SystemairVSRConfigFlow()
        flow._async_current_entries = MagicMock(return_value=[])
        flow.context = {}
        flow.async_set_unique_id = AsyncMock()
        flow._abort_if_unique_id_configured = MagicMock()
        flow.async_show_form = MagicMock(return_value={"type": "form"})

        await flow.async_step_dhcp(self._info())

        schema = flow.async_show_form.call_args.kwargs["data_schema"].schema
        defaults = {str(key): key.default() for key in schema if callable(getattr(key, "default", None))}
        self.assertEqual(defaults[CONF_IP_ADDRESS], "10.0.0.42")
        self.assertEqual(flow.async_show_form.call_args.kwargs["step_id"], "modbus_webapi")


class DiagnosticsTest(unittest.IsolatedAsyncioTestCase):
    """Diagnostics redact addresses and credentials."""

    async def test_redaction(self) -> None:
        coordinator = SimpleNamespace(
            last_update_success=True,
            update_interval=timedelta(seconds=60),
            modbus_parameters=[1, 2],
            data={"1160": 2},
        )
        runtime_data = _runtime_data(
            coordinator=coordinator,
            api_type=API_TYPE_MODBUS_WEBAPI,
            profile=SimpleNamespace(profile_id=DEVICE_PROFILE_SAVE),
            mac_address="00:1a:2b:3c:4d:5e",
            modbus_host_mac="aa:bb:cc:dd:ee:01",
            serial_number="123",
        )
        entry = _entry(
            unique_id="00:1a:2b:3c:4d:5e",
            data={CONF_IP_ADDRESS: "10.0.0.1", CONF_PASSWORD: "secret", CONF_API_TYPE: API_TYPE_MODBUS_WEBAPI},
            runtime_data=runtime_data,
        )

        result = await async_get_config_entry_diagnostics(MagicMock(), entry)

        dumped = json.dumps(result)
        for secret in ("10.0.0.1", "secret", "00:1a:2b:3c:4d:5e", "aa:bb:cc:dd:ee:01", '"123"'):
            self.assertNotIn(secret, dumped)
        self.assertEqual(result["coordinator"]["data"], {"1160": 2})
        self.assertEqual(result["device"]["profile"], DEVICE_PROFILE_SAVE)


class ModelMismatchRepairTest(unittest.IsolatedAsyncioTestCase):
    """A model mismatch raises a repair that belongs to the entry."""

    def _entry(self, model: str) -> SimpleNamespace:
        runtime_data = SimpleNamespace(
            profile=SimpleNamespace(profile_id=DEVICE_PROFILE_SAVE), client=object(), model=model, detected_model=None
        )
        return _entry(runtime_data=runtime_data)

    async def test_mismatch_creates_issue(self) -> None:
        entry = self._entry("VSR 300")
        with (
            patch("custom_components.systemair.async_read_model_text", AsyncMock(return_value="VSR 500")),
            patch("custom_components.systemair.ir") as ir,
        ):
            await _async_identify_save_model(MagicMock(), entry)
        kwargs = ir.async_create_issue.call_args.kwargs
        self.assertEqual(kwargs["config_entry_id"], "entry1")
        self.assertEqual(kwargs["translation_key"], "model_mismatch")
        self.assertEqual(ir.async_create_issue.call_args.args[2], "model_mismatch_entry1")

    async def test_match_deletes_issue(self) -> None:
        entry = self._entry("VSR 500")
        with (
            patch("custom_components.systemair.async_read_model_text", AsyncMock(return_value="VSR 500")),
            patch("custom_components.systemair.ir") as ir,
        ):
            await _async_identify_save_model(MagicMock(), entry)
        ir.async_create_issue.assert_not_called()
        ir.async_delete_issue.assert_called_once()


class ManifestAndTranslationsTest(unittest.TestCase):
    """Manifest and translations cover the new features."""

    def test_manifest(self) -> None:
        manifest = json.loads((INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["categories"], ["climate.fans_ventilation"])
        self.assertIn({"registered_devices": True}, manifest["dhcp"])
        self.assertIn("nobless/systemair_ha", manifest["documentation"])
        hacs = json.loads(Path("hacs.json").read_text(encoding="utf-8"))
        self.assertEqual(hacs["homeassistant"], "2026.12.0")

    def test_translations(self) -> None:
        for lang in ("en", "ru"):
            strings = json.loads((INTEGRATION_DIR / "translations" / f"{lang}.json").read_text(encoding="utf-8"))
            for step in ("reconfigure_modbus_tcp", "reconfigure_modbus_serial", "reconfigure_modbus_webapi"):
                self.assertIn(step, strings["config"]["step"], lang)
            for reason in ("reconfigure_successful", "reconfigure_not_supported", "wrong_device", "not_supported"):
                self.assertIn(reason, strings["config"]["abort"], lang)
            for key in ("unknown_profile", "profile_not_supported", "downgrade_not_supported"):
                self.assertIn(key, strings["exceptions"], lang)
            self.assertIn("model_mismatch", strings["issues"], lang)


if __name__ == "__main__":
    unittest.main()
