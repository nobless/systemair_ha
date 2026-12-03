"""Custom integration to integrate Systemair VSR with Home Assistant."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import (
    CONF_HOST,
    CONF_IP_ADDRESS,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    Platform,
)
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import async_get_loaded_integration

from .api import ModbusConnectionError, SystemairModbusClient, SystemairSerialClient, SystemairWebApiClient
from .const import (
    API_TYPE_HOMESOLUTION,
    API_TYPE_MODBUS_SERIAL,
    API_TYPE_MODBUS_TCP,
    API_TYPE_MODBUS_WEBAPI,
    CONF_API_TYPE,
    CONF_BAUDRATE,
    CONF_BYTESIZE,
    CONF_DEVICE_ID,
    CONF_DEVICE_PROFILE,
    CONF_FRAMING,
    CONF_IAM_ADDRESS,
    CONF_IAM_MAC,
    CONF_MODBUS_HOST_MAC,
    CONF_MODEL,
    CONF_PARITY,
    CONF_SERIAL_PORT,
    CONF_SLAVE_ID,
    CONF_STOPBITS,
    CONF_UPDATE_INTERVAL,
    CONF_WEB_API_MAX_REGISTERS,
    DEFAULT_FRAMING,
    DEFAULT_UPDATE_INTERVAL,
    DEFAULT_WEB_API_MAX_REGISTERS,
    DOMAIN,
    LOGGER,
    device_mac,
)
from .coordinator import SystemairDataUpdateCoordinator
from .data import SystemairConfigEntry, SystemairData
from .homesolution import SystemairHomeSolutionClient
from .model_identity import async_read_model_text, model_matches
from .profiles import DEVICE_PROFILE_SAVE, get_device_profile
from .systemair_api.utils.exceptions import SystemairError

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.typing import ConfigType

    from .profiles.base import DeviceProfile


PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.FAN,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.SELECT,
]


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

CARD_FILENAME = "systemair-airflow-card.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILENAME}"
CARD_PATH = Path(__file__).parent / "frontend" / CARD_FILENAME


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Serve the airflow diagram dashboard card and load it on every dashboard."""
    if hass.http is None:
        return True
    integration = async_get_loaded_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(CARD_PATH), cache_headers=True)])
    # The version query string makes browsers fetch the new card after an update.
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")
    return True


def _profile_platforms(profile: DeviceProfile) -> list[Platform]:
    """Return Home Assistant platforms supported by a profile."""
    return list(profile.supported_platforms)


def _profile_supports_api_type(profile: DeviceProfile, api_type: str) -> bool:
    """Return whether a profile can run on a connection mode."""
    return api_type in profile.supported_api_types


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Migrate an older config entry."""
    if entry.version > 1:
        # A newer version of the integration created this entry.
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="downgrade_not_supported")

    if entry.minor_version < 2:  # noqa: PLR2004
        # 1.2: Web API entries use the IAM's MAC in Home Assistant's format as
        # unique ID, so DHCP discovery and the device connection can match it.
        unique_id = entry.unique_id
        if entry.data.get(CONF_API_TYPE) == API_TYPE_MODBUS_WEBAPI and (mac := device_mac(unique_id)) and mac != unique_id:
            if hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, mac) is None:
                unique_id = mac
            else:
                LOGGER.warning("Another Systemair entry already uses %s, keeping the unique ID of entry %s", mac, entry.entry_id)
        hass.config_entries.async_update_entry(entry, unique_id=unique_id, minor_version=2)
        LOGGER.debug("Migrated Systemair entry %s to version 1.2", entry.entry_id)


async def async_setup_entry(hass: HomeAssistant, entry: SystemairConfigEntry) -> None:
    """Set up this integration using UI."""
    api_type = entry.data.get(CONF_API_TYPE, API_TYPE_MODBUS_TCP)
    try:
        profile = get_device_profile(entry.data.get(CONF_DEVICE_PROFILE))
    except ValueError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="unknown_profile",
            translation_placeholders={"profile": str(entry.data.get(CONF_DEVICE_PROFILE))},
        ) from err

    if not _profile_supports_api_type(profile, api_type):
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="profile_not_supported",
            translation_placeholders={"profile": profile.profile_id, "api_type": api_type},
        )

    _log_setup(entry, api_type, profile, version=async_get_loaded_integration(hass, entry.domain).version)
    if api_type == API_TYPE_MODBUS_WEBAPI:
        max_registers = entry.options.get(CONF_WEB_API_MAX_REGISTERS, DEFAULT_WEB_API_MAX_REGISTERS)
        client = SystemairWebApiClient(
            address=entry.data[CONF_IP_ADDRESS],
            session=async_get_clientsession(hass),
            max_registers_per_request=max_registers,
            password=entry.data.get(CONF_PASSWORD) or None,
        )
    elif api_type == API_TYPE_MODBUS_SERIAL:
        client = SystemairSerialClient(
            hass,
            entry=entry,
            port=entry.data[CONF_SERIAL_PORT],
            baudrate=entry.data[CONF_BAUDRATE],
            bytesize=entry.data[CONF_BYTESIZE],
            parity=entry.data[CONF_PARITY],
            stopbits=entry.data[CONF_STOPBITS],
            slave_id=entry.data[CONF_SLAVE_ID],
            read_blocks=profile.read_blocks,
            alarm_detail_blocks=profile.alarm_detail_blocks,
            alarm_history_blocks=profile.alarm_history_blocks,
            test_register=profile.test_register,
        )
        await _async_start_modbus_client(client)
    elif api_type == API_TYPE_HOMESOLUTION:
        client = SystemairHomeSolutionClient(
            username=entry.data[CONF_USERNAME],
            password=entry.data[CONF_PASSWORD],
            device_id=entry.data[CONF_DEVICE_ID],
        )
        try:
            await client.start()
        except (SystemairError, OSError) as err:
            # The authenticator wraps network failures in AuthenticationError, so a
            # cloud outage at boot cannot be told apart from bad credentials here.
            # Retry setup instead of failing permanently; persistent auth problems
            # still surface through the coordinator's reauth threshold.
            await client.stop()
            msg = f"Unable to connect to Systemair HomeSolution: {err}"
            raise ConfigEntryNotReady(msg) from err
    else:
        # Default to Modbus TCP
        client = SystemairModbusClient(
            hass,
            entry=entry,
            host=entry.data[CONF_HOST],
            port=entry.data[CONF_PORT],
            slave_id=entry.data[CONF_SLAVE_ID],
            framing=entry.data.get(CONF_FRAMING, DEFAULT_FRAMING),
            read_blocks=profile.read_blocks,
            alarm_detail_blocks=profile.alarm_detail_blocks,
            alarm_history_blocks=profile.alarm_history_blocks,
            test_register=profile.test_register,
        )
        await _async_start_modbus_client(client)

    update_interval = (
        DEFAULT_UPDATE_INTERVAL if api_type == API_TYPE_HOMESOLUTION else entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
    )
    coordinator = SystemairDataUpdateCoordinator(
        hass=hass,
        client=client,
        config_entry=entry,
        update_interval_seconds=update_interval,
    )

    model = entry.options.get(CONF_MODEL, entry.data.get(CONF_MODEL, "VSR 300"))

    entry.runtime_data = SystemairData(
        client=client,
        coordinator=coordinator,
        integration=async_get_loaded_integration(hass, entry.domain),
        model=model,
        api_type=api_type,
        profile=profile,
    )
    _apply_linked_iam(entry)

    if api_type == API_TYPE_MODBUS_WEBAPI:
        await coordinator.async_setup_webapi()
        await coordinator.async_config_entry_first_refresh()
    elif api_type == API_TYPE_HOMESOLUTION:
        coordinator.async_set_updated_data(client.unit)
    else:
        # Modbus TCP / Serial: fetch data before platforms are set up so entities
        # (and the climate HVAC mode list) are built from real register values,
        # and raise ConfigEntryNotReady when the unit is unreachable.
        try:
            await coordinator.async_config_entry_first_refresh()
        except Exception:
            await client.stop()
            raise
        await _async_identify_save_model(hass, entry)

    # Keep the title in sync with the model chosen in options. Done before the
    # update listener is registered so it doesn't trigger another reload.
    if (options_model := entry.options.get(CONF_MODEL)) and entry.title != options_model:
        hass.config_entries.async_update_entry(entry, title=options_model)

    entry.async_on_unload(entry.add_update_listener(async_options_update_listener))

    LOGGER.debug("Setting up platforms for %s: %s", entry.title, _profile_platforms(profile))
    await hass.config_entries.async_forward_entry_setups(entry, _profile_platforms(profile))


def _log_setup(entry: SystemairConfigEntry, api_type: str, profile: DeviceProfile, *, version: object = None) -> None:
    """Log the integration version and the connection settings an entry is set up with, without credentials."""
    if not LOGGER.isEnabledFor(logging.DEBUG):
        return
    LOGGER.debug(
        "Setting up %s with Systemair integration %s (entry %s): connection %s, profile %s, options %s",
        entry.title,
        version,
        entry.entry_id,
        api_type,
        profile.profile_id,
        dict(entry.options),
    )
    data = entry.data
    if api_type == API_TYPE_MODBUS_WEBAPI:
        LOGGER.debug(
            "Connecting over the Web API to %s (password %s)", data[CONF_IP_ADDRESS], "set" if data.get(CONF_PASSWORD) else "not set"
        )
    elif api_type == API_TYPE_MODBUS_SERIAL:
        LOGGER.debug(
            "Connecting over Modbus RTU on %s: %s baud, %s%s%s, device address %s",
            data[CONF_SERIAL_PORT],
            data[CONF_BAUDRATE],
            data[CONF_BYTESIZE],
            data[CONF_PARITY],
            data[CONF_STOPBITS],
            data[CONF_SLAVE_ID],
        )
    elif api_type == API_TYPE_HOMESOLUTION:
        LOGGER.debug("Connecting to the HomeSolution cloud for device %s", data[CONF_DEVICE_ID])
    else:
        LOGGER.debug(
            "Connecting over Modbus TCP to %s:%s, device address %s, framing %s",
            data[CONF_HOST],
            data[CONF_PORT],
            data[CONF_SLAVE_ID],
            data.get(CONF_FRAMING, DEFAULT_FRAMING),
        )


def _apply_linked_iam(entry: SystemairConfigEntry) -> None:
    """
    Use the network devices linked to a Modbus entry.

    The IAM's MAC links the device and its address opens the IAM's page. The
    Modbus host's MAC (a TCP gateway or network RS485 adapter) links it too.
    """
    if entry.runtime_data.api_type not in (API_TYPE_MODBUS_TCP, API_TYPE_MODBUS_SERIAL):
        return
    entry.runtime_data.mac_address = entry.data.get(CONF_IAM_MAC)
    entry.runtime_data.modbus_host_mac = entry.data.get(CONF_MODBUS_HOST_MAC)
    if entry.runtime_data.modbus_host_mac:
        LOGGER.debug("Linked Modbus host: MAC %s", entry.runtime_data.modbus_host_mac)
    if iam_address := entry.data.get(CONF_IAM_ADDRESS):
        entry.runtime_data.configuration_url = f"http://{iam_address}"
    if entry.runtime_data.mac_address or iam_address:
        LOGGER.debug("Linked IAM: MAC %s, address %s", entry.runtime_data.mac_address, iam_address)


async def _async_start_modbus_client(client: SystemairModbusClient | SystemairSerialClient) -> None:
    """Take the client's unit on the shared Modbus connection."""
    try:
        await client.start()
    except ModbusConnectionError as err:
        # Another integration uses the same gateway or port with other settings.
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="device_in_use",
            translation_placeholders={"endpoint": client.endpoint, "error": str(err.__cause__ or err)},
        ) from err


async def _async_identify_save_model(hass: HomeAssistant, entry: SystemairConfigEntry) -> None:
    """Read the model name the unit reports and warn when it differs from the configured one."""
    runtime_data = entry.runtime_data
    if runtime_data.profile.profile_id != DEVICE_PROFILE_SAVE:
        return
    detected = await async_read_model_text(runtime_data.client)
    runtime_data.detected_model = detected
    issue_id = f"model_mismatch_{entry.entry_id}"
    if detected is None:
        LOGGER.debug("The unit did not report a model name")
        return
    if model_matches(runtime_data.model, detected):
        LOGGER.debug("Unit reports model %s", detected)
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    LOGGER.warning(
        "The unit reports model %s, but %s is configured. Airflow and power estimates use the configured model; "
        "change it in the integration options if it is wrong.",
        detected,
        runtime_data.model,
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        config_entry_id=entry.entry_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="model_mismatch",
        translation_placeholders={"title": entry.title, "detected": detected, "configured": runtime_data.model},
    )


async def async_options_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update."""
    LOGGER.debug("Options of %s changed to %s, reloading", entry.title, dict(entry.options))
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle removal of an entry."""
    LOGGER.debug("Unloading %s (entry %s)", entry.title, entry.entry_id)
    profile = getattr(entry.runtime_data, "profile", None)
    if profile is None:
        try:
            profile = get_device_profile(entry.data.get(CONF_DEVICE_PROFILE))
        except ValueError as err:
            LOGGER.warning("Unable to resolve Systemair profile while unloading entry %s: %s", entry.entry_id, err)

    unload_platforms = _profile_platforms(profile) if profile is not None else PLATFORMS
    await hass.config_entries.async_unload_platforms_or_raise(entry, unload_platforms)

    api_type = entry.data.get(CONF_API_TYPE, API_TYPE_MODBUS_TCP)
    if api_type in (API_TYPE_MODBUS_TCP, API_TYPE_MODBUS_SERIAL, API_TYPE_HOMESOLUTION):
        await entry.runtime_data.client.stop()


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry."""
    await async_unload_entry(hass, entry)
    await async_setup_entry(hass, entry)
