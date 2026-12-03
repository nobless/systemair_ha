"""DataUpdateCoordinator for Systemair."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed, UpdateFailedUnreachable

from .api import (
    ModbusConnectionError,
    SystemairApiClientCommunicationError,
    SystemairApiClientError,
    SystemairAuthError,
    SystemairAuthExpiredError,
    SystemairAuthRequiredError,
    SystemairClientBase,
    SystemairWebApiClient,
)
from .const import (
    CONF_ENABLE_ALARM_DETAILS,
    CONF_ENABLE_ALARM_HISTORY,
    DOMAIN,
    LOGGER,
    default_enable_alarm_details,
    default_enable_alarm_history,
)
from .homesolution import SystemairHomeSolutionClient
from .homesolution_mapping import resolve_homesolution_value
from .modbus import IntegerType, ModbusParameter, RegisterType, parameter_map

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .data import SystemairConfigEntry


# Consecutive failed WebAPI/Modbus polls served from the last known data before
# the coordinator reports the update as failed.
TRANSIENT_FAILURE_THRESHOLD = 3

# A failed Modbus poll is retried once after this delay to ride out a single
# dropped or corrupted frame on the gateway.
MODBUS_POLL_RETRY_DELAY = 2.0

# Most changed registers listed in one debug line; the rest are counted.
MAX_LOGGED_CHANGES = 60

_REGISTER_NAMES: dict[int, str] = {}


def _register_label(address_0based: int) -> str:
    """Return the one-based address of a register, with its SAVE name when known, for logs."""
    if not _REGISTER_NAMES:
        _REGISTER_NAMES.update({param.register - 1: param.short for param in parameter_map.values()})
    name = _REGISTER_NAMES.get(address_0based)
    return f"{name}({address_0based + 1})" if name else str(address_0based + 1)


def _log_register_changes(old: dict[str, Any] | None, new: dict[str, Any]) -> None:
    """Log which raw registers changed since the previous poll, with one-based addresses."""
    if not LOGGER.isEnabledFor(logging.DEBUG):
        return
    if not old:
        LOGGER.debug(
            "First poll returned %d registers (one-based address: raw value): %s",
            len(new),
            {int(key) + 1: value for key, value in sorted(new.items(), key=lambda item: int(item[0]))},
        )
        return
    changes = [
        f"{_register_label(int(key))} {old.get(key)}->{value}"
        for key, value in sorted(new.items(), key=lambda item: int(item[0]))
        if old.get(key) != value
    ]
    if not changes:
        LOGGER.debug("Poll returned %d registers, none changed", len(new))
        return
    more = f" (+{len(changes) - MAX_LOGGED_CHANGES} more)" if len(changes) > MAX_LOGGED_CHANGES else ""
    LOGGER.debug("Poll returned %d registers, %d changed: %s%s", len(new), len(changes), ", ".join(changes[:MAX_LOGGED_CHANGES]), more)


class InvalidBooleanValueError(HomeAssistantError):
    """Exception raised for invalid boolean values."""

    def __init__(self) -> None:
        """Initialize."""
        super().__init__("Value must be a boolean")


def _update_failed(err: Exception) -> UpdateFailed:
    """
    Wrap a failed poll in the matching coordinator exception.

    Connection problems mean the unit or gateway cannot be reached, which the
    coordinator logs once at info level instead of as an error every outage.
    """
    if isinstance(err, (ModbusConnectionError, SystemairApiClientCommunicationError, TimeoutError, OSError)):
        return UpdateFailedUnreachable(str(err))
    return UpdateFailed(str(err))


class SystemairDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Class to manage fetching data from the API."""

    _transient_failures = 0

    config_entry: SystemairConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        client: SystemairClientBase,
        config_entry: SystemairConfigEntry,
        update_interval_seconds: int = 60,
    ) -> None:
        """Initialize."""
        self.client = client
        self.config_entry = config_entry
        self._is_webapi = isinstance(client, SystemairWebApiClient)
        self._is_homesolution = isinstance(client, SystemairHomeSolutionClient)

        if self._is_homesolution:
            self.client.set_update_callback(self.async_set_updated_data_from_ws)

        self.modbus_parameters: list[ModbusParameter] = []
        LOGGER.debug("Coordinator uses %s, polling every %ss", type(client).__name__, update_interval_seconds)

        super().__init__(
            hass=hass,
            logger=LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=update_interval_seconds),
        )

    def register_modbus_parameters(self, modbus_parameter: ModbusParameter) -> None:
        """Register a Modbus parameter to be updated (for WebAPI)."""
        if not self._is_webapi:
            return

        if modbus_parameter not in self.modbus_parameters:
            self.modbus_parameters.append(modbus_parameter)

        if modbus_parameter.combine_with_32_bit:
            combine_with = next(
                (param for param in parameter_map.values() if param.register == modbus_parameter.combine_with_32_bit),
                None,
            )

            if combine_with and combine_with not in self.modbus_parameters:
                self.modbus_parameters.append(combine_with)

    def get_modbus_data(self, register: ModbusParameter) -> float | bool | None:
        """Get the data for a Modbus register."""
        if self._is_webapi:
            self.register_modbus_parameters(register)

        if self.data is None:
            return None

        if self._is_homesolution:
            # HomeSolution Logic
            # The data stored in self.data is the VentilationUnit object if homesolution
            if isinstance(self.data, dict):
                # Fallback if for some reason it is a dict (should not happen with new logic)
                pass
            else:
                return resolve_homesolution_value(self.data, register)

        value = self.data.get(str(register.register - 1))

        if value is None:
            return None
        if register.boolean:
            return value != 0
        value = int(value)

        if register.combine_with_32_bit:
            high = self.data.get(str(register.combine_with_32_bit - 1))
            if high is None:
                return None
            value += int(high) << 16

        if register.sig == IntegerType.INT and value > (1 << 15) - 1:
            value = -(65536 - value)
        return value / (register.scale_factor or 1)

    def has_modbus_data(self, register: ModbusParameter) -> bool:
        """Return whether the active transport exposes a register value."""
        if not self._is_homesolution:
            return True
        return self.data is not None and not isinstance(self.data, dict) and resolve_homesolution_value(self.data, register) is not None

    def supports_modbus_data(self, register: ModbusParameter) -> bool:
        """Return whether the active transport declares a readable capability."""
        return not self._is_homesolution or self.client.supports_register(register)

    @property
    def homesolution_capabilities_complete(self) -> bool:
        """Return whether optional cloud entities can be filtered safely."""
        return self._is_homesolution and self.client.capabilities_discovered

    def _register_raw_address(self, address_1based: int) -> None:
        """Make sure a raw register address is polled by the WebAPI transport."""
        if not self._is_webapi or any(param.register == address_1based for param in self.modbus_parameters):
            return
        self.modbus_parameters.append(
            ModbusParameter(
                register=address_1based,
                sig=IntegerType.UINT,
                reg_type=RegisterType.Holding,
                short=f"RAW_{address_1based}",
                description=f"Raw register {address_1based}",
            )
        )

    def get_raw_register(self, address_1based: int) -> Any | None:
        """Read an unscaled SAVE register address from the active transport."""
        if self._is_homesolution:
            if self.data is None:
                return None
            if not isinstance(self.data, dict):
                return self.data.get_raw_modbus_register(address_1based)
            return self.data.get(str(address_1based - 1))
        self._register_raw_address(address_1based)
        if self.data is None:
            return None
        return self.data.get(str(address_1based - 1))

    def has_raw_register(self, address_1based: int) -> bool:
        """Return whether an unscaled SAVE address exists in current data."""
        return self.get_raw_register(address_1based) is not None

    def can_set_modbus_data(self, register: ModbusParameter) -> bool:
        """Return whether the active transport can write this register."""
        return not self._is_homesolution or self.client.can_write_register(register)

    def can_set_modbus_data_32bit(self, register: ModbusParameter) -> bool:
        """Return whether the active transport can write both halves of a value."""
        return not self._is_homesolution or self.client.can_write_registers_32bit(register)

    async def async_refresh_after_write(self) -> None:
        """Publish cloud readback locally or refresh the active local transport."""
        if self._is_homesolution:
            if self.client.unit is not None:
                self.async_set_updated_data(self.client.unit)
            return
        await self.async_request_refresh()

    def _apply_written_values(self, values: dict[int, int]) -> None:
        """
        Show an accepted write right away instead of after the next poll.

        Only for register-dict transports; the following refresh replaces the
        value with the unit's readback.
        """
        if self._is_homesolution or not isinstance(self.data, dict):
            return
        self.data = {**self.data, **{str(address - 1): value for address, value in values.items()}}
        self.async_update_listeners()

    async def set_modbus_data(self, register: ModbusParameter, value: Any) -> None:
        """Set the data for a Modbus register."""
        if register.boolean:
            if not isinstance(value, bool):
                raise InvalidBooleanValueError
            value_to_write = 1 if value else 0
        else:
            value_to_write = int(value * (register.scale_factor or 1))
            if register.min_value is not None and value_to_write < register.min_value:
                value_to_write = register.min_value
            if register.max_value is not None and value_to_write > register.max_value:
                value_to_write = register.max_value
            if value_to_write < 0 and register.sig == IntegerType.INT and not self._is_homesolution:
                # Modbus registers are 16-bit; signed values go out as two's complement.
                value_to_write &= 0xFFFF

        LOGGER.debug(
            "Setting %s (register %s) to %r: raw value %s (scale %s, limits %s..%s)",
            register.short,
            register.register,
            value,
            value_to_write,
            register.scale_factor or 1,
            register.min_value,
            register.max_value,
        )
        try:
            await self.client.write_register(register.register, value_to_write)
            self._apply_written_values({register.register: value_to_write})
            await self.async_refresh_after_write()
        except (SystemairAuthError, SystemairAuthExpiredError, SystemairAuthRequiredError) as exc:
            # ConfigEntryAuthFailed only starts reauth from a coordinator update;
            # from a service call start it explicitly and report a normal error.
            self.config_entry.async_start_reauth(self.hass)
            msg = f"Authentication failed while writing register {register.register}: {exc}"
            raise HomeAssistantError(msg) from exc
        except (ModbusConnectionError, SystemairApiClientError) as exc:
            msg = f"Failed to write to register {register.register}: {exc}"
            raise HomeAssistantError(msg) from exc

    async def async_set_modbus_data_32bit(self, register: ModbusParameter, value: int) -> None:
        """Set the data for a 32-bit Modbus register."""
        LOGGER.debug("Setting 32-bit %s (registers %s-%s) to %s", register.short, register.register, register.register + 1, value)
        try:
            await self.client.write_registers_32bit(register.register, value)
            self._apply_written_values({register.register: value & 0xFFFF, register.register + 1: (value >> 16) & 0xFFFF})
            await self.async_refresh_after_write()
        except (SystemairAuthError, SystemairAuthExpiredError, SystemairAuthRequiredError) as exc:
            # ConfigEntryAuthFailed only starts reauth from a coordinator update;
            # from a service call start it explicitly and report a normal error.
            self.config_entry.async_start_reauth(self.hass)
            msg = f"Authentication failed while writing register {register.register}: {exc}"
            raise HomeAssistantError(msg) from exc
        except (ModbusConnectionError, SystemairApiClientError) as exc:
            msg = f"Failed to write to 32-bit register starting at {register.register}: {exc}"
            raise HomeAssistantError(msg) from exc

    async def async_set_modbus_registers(self, register: ModbusParameter, values: list[int]) -> None:
        """Write raw values to consecutive holding registers starting at ``register``."""
        LOGGER.debug("Setting %s (registers starting at %s) to %s", register.short, register.register, values)
        try:
            await self.client.write_registers(register.register, values)
            self._apply_written_values({register.register + offset: value for offset, value in enumerate(values)})
            await self.async_refresh_after_write()
        except (SystemairAuthError, SystemairAuthExpiredError, SystemairAuthRequiredError) as exc:
            self.config_entry.async_start_reauth(self.hass)
            msg = f"Authentication failed while writing registers starting at {register.register}: {exc}"
            raise HomeAssistantError(msg) from exc
        except (ModbusConnectionError, SystemairApiClientError) as exc:
            msg = f"Failed to write registers starting at {register.register}: {exc}"
            raise HomeAssistantError(msg) from exc

    def async_set_updated_data_from_ws(self) -> None:
        """Update data from WebSocket callback."""
        if self.client.unit:
            LOGGER.debug("HomeSolution pushed an update")
            self.hass.loop.call_soon_threadsafe(self.async_set_updated_data, self.client.unit)

    async def async_setup_webapi(self) -> None:
        """Set up coordinator for WebAPI (get device info)."""
        if not self._is_webapi:
            return

        try:
            menu = await self.client.async_get_endpoint("menu")
            unit_version = await self.client.async_get_endpoint("unit_version")
            self.config_entry.runtime_data.mac_address = menu.get("mac", "Unknown")
            self.config_entry.runtime_data.serial_number = unit_version.get("System Serial Number", "Unknown")
            self.config_entry.runtime_data.mb_hw_version = unit_version.get("MB HW version", "Unknown")
            self.config_entry.runtime_data.mb_model = unit_version.get("MB Model", "Unknown")
            self.config_entry.runtime_data.mb_sw_version = unit_version.get("MB SW version", "Unknown")
            self.config_entry.runtime_data.iam_sw_version = unit_version.get("IAM SW version", "Unknown")
            LOGGER.debug("IAM at %s reports menu %s and unit version %s", self.client.address, menu, unit_version)

            # Set configuration URL for web interface access
            if hasattr(self.client, "address"):
                self.config_entry.runtime_data.configuration_url = f"http://{self.client.address}"

            # Required for setup of climate entity
            self.register_modbus_parameters(parameter_map["REG_FUNCTION_ACTIVE_HEATER"])
            self.register_modbus_parameters(parameter_map["REG_FUNCTION_ACTIVE_COOLER"])
        except SystemairApiClientError as exception:
            LOGGER.error("Failed to setup WebAPI: %s", exception)

    async def _async_update_webapi_data(self, *, enable_alarm_details: bool, enable_alarm_history: bool) -> dict[str, Any]:
        """
        Poll the WebAPI, riding out short gateway hiccups.

        SAVECONNECT 2.0 gateways regularly drop single requests. Up to
        TRANSIENT_FAILURE_THRESHOLD consecutive failed (or partially failed)
        polls keep the last known values; after that the update fails so
        entities go unavailable instead of silently showing stale data.
        """
        partial_error: Exception | None = None
        try:
            # The first refresh reads every block so all entities have data
            # immediately; later polls only read registers entities asked for.
            if self.modbus_parameters and self.data is not None:
                LOGGER.debug("Polling the %d registers entities use", len(self.modbus_parameters))
                new_data = await self.client.async_get_data(self.modbus_parameters)
                partial_error = getattr(self.client, "last_read_error", None)
            else:
                new_data = await self.client.get_all_data(
                    enable_alarm_details=enable_alarm_details,
                    enable_alarm_history=enable_alarm_history,
                )
        except (SystemairAuthError, SystemairAuthExpiredError, SystemairAuthRequiredError):
            raise
        except (ModbusConnectionError, SystemairApiClientError) as err:
            return self._transient_failure(err)

        _log_register_changes(self.data, new_data)
        merged = {**self.data, **new_data} if self.data else new_data
        if partial_error is not None:
            self._transient_failure(partial_error)
            return merged
        self._transient_failures = 0
        return merged

    async def _async_update_modbus_data(self, *, enable_alarm_details: bool, enable_alarm_history: bool) -> dict[str, Any]:
        """
        Poll Modbus TCP/serial, riding out short gateway hiccups.

        The client already retries single requests. On top of that, a failed
        poll is retried once after a short pause, and up to
        TRANSIENT_FAILURE_THRESHOLD consecutive failed polls keep the last
        known values. The first refresh is never retried or served from cache,
        so setup still fails fast when the unit is unreachable.
        """
        read = partial(self.client.get_all_data, enable_alarm_details=enable_alarm_details, enable_alarm_history=enable_alarm_history)
        try:
            new_data = await read()
        except (ModbusConnectionError, SystemairApiClientError) as err:
            if self.data is None:
                raise _update_failed(err) from err
            LOGGER.debug("Modbus poll failed, retrying once in %.0fs: %s", MODBUS_POLL_RETRY_DELAY, err)
            await asyncio.sleep(MODBUS_POLL_RETRY_DELAY)
            try:
                new_data = await read()
            except (ModbusConnectionError, SystemairApiClientError) as retry_err:
                return self._transient_failure(retry_err)

        if self._transient_failures:
            LOGGER.debug("Modbus poll recovered after %d failed polls", self._transient_failures)
        _log_register_changes(self.data, new_data)
        self._transient_failures = 0
        return new_data

    def _transient_failure(self, err: Exception) -> dict[str, Any]:
        """Count a failed poll and return cached data while within tolerance."""
        self._transient_failures += 1
        if self.data is None or self._transient_failures > TRANSIENT_FAILURE_THRESHOLD:
            raise _update_failed(err) from err
        LOGGER.debug(
            "Poll failed (%d/%d), keeping last known values: %s",
            self._transient_failures,
            TRANSIENT_FAILURE_THRESHOLD,
            err,
        )
        return self.data

    @property
    def alarm_details_enabled(self) -> bool:
        """Return whether polls include the per-alarm detail registers."""
        return self.config_entry.options.get(CONF_ENABLE_ALARM_DETAILS, default_enable_alarm_details(is_webapi=self._is_webapi))

    async def _async_update_data(self) -> dict[str, Any]:
        """Update data via library."""
        try:
            enable_alarm_details = self.alarm_details_enabled
            enable_alarm_history = self.config_entry.options.get(
                CONF_ENABLE_ALARM_HISTORY, default_enable_alarm_history(is_webapi=self._is_webapi)
            )
            LOGGER.debug("Polling (alarm details: %s, alarm history: %s)", enable_alarm_details, enable_alarm_history)
            if self._is_webapi:
                return await self._async_update_webapi_data(
                    enable_alarm_details=enable_alarm_details,
                    enable_alarm_history=enable_alarm_history,
                )

            if not self._is_homesolution:
                return await self._async_update_modbus_data(
                    enable_alarm_details=enable_alarm_details,
                    enable_alarm_history=enable_alarm_history,
                )

            # HomeSolution: get_all_data returns the VentilationUnit object
            return await self.client.get_all_data(
                enable_alarm_details=enable_alarm_details,
                enable_alarm_history=enable_alarm_history,
            )
        except (SystemairAuthError, SystemairAuthExpiredError, SystemairAuthRequiredError) as exception:
            raise ConfigEntryAuthFailed(str(exception)) from exception
        except (ModbusConnectionError, SystemairApiClientError) as exception:
            raise _update_failed(exception) from exception
