"""Diagnostics support for Systemair."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_IP_ADDRESS, CONF_PASSWORD, CONF_USERNAME

from .const import CONF_DEVICE_ID, CONF_IAM_ADDRESS, CONF_IAM_MAC, CONF_MODBUS_HOST_MAC

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .data import SystemairConfigEntry

TO_REDACT = {
    CONF_HOST,
    CONF_IP_ADDRESS,
    CONF_PASSWORD,
    CONF_USERNAME,
    CONF_DEVICE_ID,
    CONF_IAM_ADDRESS,
    CONF_IAM_MAC,
    CONF_MODBUS_HOST_MAC,
    "unique_id",
    "mac_address",
    "serial_number",
    "configuration_url",
}


def _coordinator_data(data: Any) -> Any:
    """Return coordinator data in a JSON-friendly form."""
    if data is None or isinstance(data, dict):
        return data
    if is_dataclass(data) and not isinstance(data, type):
        return asdict(data)
    # HomeSolution keeps a VentilationUnit object instead of a register dict.
    return {key: value for key, value in vars(data).items() if not key.startswith("_")} if hasattr(data, "__dict__") else repr(data)


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: SystemairConfigEntry) -> dict[str, Any]:  # noqa: ARG001
    """Return diagnostics for a config entry."""
    runtime_data = entry.runtime_data
    coordinator = runtime_data.coordinator

    return {
        "entry": async_redact_data(
            {
                "title": entry.title,
                "version": f"{entry.version}.{entry.minor_version}",
                "unique_id": entry.unique_id,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            TO_REDACT,
        ),
        "device": async_redact_data(
            {
                "api_type": runtime_data.api_type,
                "profile": runtime_data.profile.profile_id,
                "model": runtime_data.model,
                "detected_model": runtime_data.detected_model,
                "mb_model": runtime_data.mb_model,
                "mb_hw_version": runtime_data.mb_hw_version,
                "mb_sw_version": runtime_data.mb_sw_version,
                "iam_sw_version": runtime_data.iam_sw_version,
                "serial_number": runtime_data.serial_number,
                "mac_address": runtime_data.mac_address,
                "modbus_host_mac": runtime_data.modbus_host_mac,
                "configuration_url": runtime_data.configuration_url,
            },
            TO_REDACT,
        ),
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval": coordinator.update_interval.total_seconds() if coordinator.update_interval else None,
            "polled_registers": len(coordinator.modbus_parameters),
            "data": async_redact_data(_coordinator_data(coordinator.data), TO_REDACT),
        },
    }
