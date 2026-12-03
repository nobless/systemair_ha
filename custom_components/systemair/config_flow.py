"""Config flow for Systemair VSR integration."""

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_IP_ADDRESS, CONF_PASSWORD, CONF_PORT, CONF_USERNAME, UnitOfVolumeFlowRate
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    ModbusConnectionError,
    SystemairApiClientCommunicationError,
    SystemairApiClientError,
    SystemairApiClientNotFoundError,
    SystemairAuthError,
    SystemairAuthRequiredError,
    SystemairModbusClient,
    SystemairSerialClient,
    SystemairWebApiClient,
)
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
    CONF_ENABLE_ALARM_DETAILS,
    CONF_ENABLE_ALARM_HISTORY,
    CONF_EXTRACT_AIRFLOW_MAX,
    CONF_FRAMING,
    CONF_IAM_ADDRESS,
    CONF_IAM_MAC,
    CONF_MODBUS_HOST_MAC,
    CONF_MODEL,
    CONF_PARITY,
    CONF_SERIAL_PORT,
    CONF_SLAVE_ID,
    CONF_STOPBITS,
    CONF_SUPPLY_AIRFLOW_MAX,
    CONF_UPDATE_INTERVAL,
    CONF_WEB_API_MAX_REGISTERS,
    DEFAULT_BAUDRATE,
    DEFAULT_BYTESIZE,
    DEFAULT_FRAMING,
    DEFAULT_PARITY,
    DEFAULT_PORT,
    DEFAULT_SERIAL_PORT,
    DEFAULT_SLAVE_ID,
    DEFAULT_STOPBITS,
    DEFAULT_UPDATE_INTERVAL,
    DEFAULT_WEB_API_MAX_REGISTERS,
    DOMAIN,
    FRAMING_RTU_OVER_TCP,
    FRAMING_TCP,
    LOGGER,
    MODEL_SPECS,
    SERIAL_BAUDRATES,
    SERIAL_BYTESIZES,
    SERIAL_PARITIES,
    SERIAL_STOPBITS,
    default_enable_alarm_details,
    default_enable_alarm_history,
    device_mac,
    resolve_model_specs,
)
from .profiles import (
    DEVICE_PROFILE_AUTO,
    DEVICE_PROFILE_LEGACY_D24810,
    DEVICE_PROFILE_SAVE,
    get_device_profile,
    iter_device_profiles,
)
from .profiles.detection import ProfileDetectionError, async_detect_profile

if TYPE_CHECKING:
    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

PROFILE_LABELS = {
    DEVICE_PROFILE_AUTO: "Auto",
    DEVICE_PROFILE_SAVE: "SAVE",
    DEVICE_PROFILE_LEGACY_D24810: "Legacy Residential / D24810",
}


class ProfileAutoDetectionFailedError(ModbusConnectionError):
    """Raised when profile auto-detection cannot choose a profile safely."""


def _profile_options_for_api_type(api_type: str) -> tuple[str, ...]:
    """Return profile choices supported by a connection mode."""
    if api_type in (API_TYPE_MODBUS_TCP, API_TYPE_MODBUS_SERIAL):
        return (DEVICE_PROFILE_AUTO, DEVICE_PROFILE_SAVE, DEVICE_PROFILE_LEGACY_D24810)
    return (DEVICE_PROFILE_SAVE,)


def _profile_selector_options(api_type: str) -> list[selector.SelectOptionDict]:
    """Return labeled profile options for Home Assistant selectors."""
    return [
        selector.SelectOptionDict(value=profile_id, label=PROFILE_LABELS[profile_id])
        for profile_id in _profile_options_for_api_type(api_type)
    ]


def _modbus_model_options() -> list[str]:
    """Return model choices for all concrete Modbus profiles."""
    options = dict.fromkeys(MODEL_SPECS)
    for profile in iter_device_profiles():
        for model in profile.model_options:
            options.setdefault(model, None)
    return list(options)


def _airflow_calibration_suggestions(model: str, profile: Any, options: dict[str, Any]) -> dict[str, float]:
    """Return per-side airflow values suggested by model data or saved options."""
    specs = resolve_model_specs(model, profile.model_aliases)
    if specs is None or (passport_max := specs.get("max_airflow_m3h")) is None:
        return {}

    suggestions: dict[str, float] = {}
    if specs.get("supply_fans", 0):
        suggestions[CONF_SUPPLY_AIRFLOW_MAX] = float(options.get(CONF_SUPPLY_AIRFLOW_MAX, passport_max))
    if specs.get("extract_fans", 0):
        suggestions[CONF_EXTRACT_AIRFLOW_MAX] = float(options.get(CONF_EXTRACT_AIRFLOW_MAX, passport_max))
    return suggestions


def _reset_airflow_calibration_on_model_change(user_input: dict[str, Any], current_model: str) -> dict[str, Any]:
    """Remove calibration values when the selected unit model changes."""
    normalized_input = dict(user_input)
    if normalized_input.get(CONF_MODEL) != current_model:
        normalized_input.pop(CONF_SUPPLY_AIRFLOW_MAX, None)
        normalized_input.pop(CONF_EXTRACT_AIRFLOW_MAX, None)
    return normalized_input


def _profile_client_kwargs(profile_id: str) -> dict[str, Any]:
    """Return client register settings for a concrete profile."""
    profile = get_device_profile(profile_id)
    return {
        "read_blocks": profile.read_blocks,
        "alarm_detail_blocks": profile.alarm_detail_blocks,
        "alarm_history_blocks": profile.alarm_history_blocks,
        "test_register": profile.test_register,
    }


_REDACTED_INPUT_KEYS = frozenset({CONF_PASSWORD, CONF_USERNAME})


def _log_input(step: str, user_input: dict[str, Any]) -> None:
    """Log what was entered in a flow step, without credentials."""
    LOGGER.debug(
        "Flow step %s submitted: %s",
        step,
        {key: "**REDACTED**" if key in _REDACTED_INPUT_KEYS and value else value for key, value in user_input.items()},
    )


def _label_for(mapping: dict[str, Any], value: Any, default: str) -> str:
    """Return the form label stored for a normalized serial setting."""
    return next((label for label, mapped in mapping.items() if mapped == value), default)


def _tcp_schema(defaults: dict[str, Any]) -> dict[Any, Any]:
    """Return the Modbus TCP connection fields."""
    return {
        vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, vol.UNDEFINED)): selector.TextSelector(),
        vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.Coerce(int),
        vol.Required(CONF_SLAVE_ID, default=defaults.get(CONF_SLAVE_ID, DEFAULT_SLAVE_ID)): vol.Coerce(int),
        vol.Required(CONF_FRAMING, default=defaults.get(CONF_FRAMING, DEFAULT_FRAMING)): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(value=FRAMING_TCP, label="Modbus TCP"),
                    selector.SelectOptionDict(value=FRAMING_RTU_OVER_TCP, label="Modbus RTU over TCP"),
                ],
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
    }


def _iam_schema(defaults: dict[str, Any]) -> dict[Any, Any]:
    """Return the optional fields that link a Modbus entry to an IAM on the network."""
    text = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT))
    return {
        vol.Optional(CONF_IAM_ADDRESS, description={"suggested_value": defaults.get(CONF_IAM_ADDRESS)}): text,
        vol.Optional(CONF_IAM_MAC, description={"suggested_value": defaults.get(CONF_IAM_MAC)}): text,
    }


# Returned by _async_read_iam_mac when the IAM could not be reached at all.
_IAM_UNREACHABLE = object()


def _host_mac_schema(defaults: dict[str, Any]) -> dict[Any, Any]:
    """Return the optional field that links a Modbus entry to the Modbus host on the network."""
    text = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT))
    return {vol.Optional(CONF_MODBUS_HOST_MAC, description={"suggested_value": defaults.get(CONF_MODBUS_HOST_MAC)}): text}


def _resolve_host_mac(user_input: dict[str, Any], errors: dict[str, str]) -> dict[str, Any]:
    """Return the Modbus host MAC to store, normalized, or flag a value that isn't a MAC."""
    typed = (user_input.get(CONF_MODBUS_HOST_MAC) or "").strip()
    mac = device_mac(typed) if typed else None
    if typed and mac is None:
        errors[CONF_MODBUS_HOST_MAC] = "invalid_mac"
        return {}
    return {CONF_MODBUS_HOST_MAC: mac}


def _is_ip_address(value: Any) -> bool:
    """Return True when the value is an IP address rather than a host name."""
    try:
        ipaddress.ip_address(str(value))
    except ValueError:
        return False
    return True


def _serial_schema(defaults: dict[str, Any]) -> dict[Any, Any]:
    """Return the Modbus serial connection fields, with stored values shown as form labels."""
    return {
        vol.Required(CONF_SERIAL_PORT, default=defaults.get(CONF_SERIAL_PORT, DEFAULT_SERIAL_PORT)): selector.TextSelector(),
        vol.Required(CONF_BAUDRATE, default=str(defaults.get(CONF_BAUDRATE, DEFAULT_BAUDRATE))): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[str(b) for b in SERIAL_BAUDRATES],
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(
            CONF_BYTESIZE, default=_label_for(SERIAL_BYTESIZES, defaults.get(CONF_BYTESIZE), DEFAULT_BYTESIZE)
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=list(SERIAL_BYTESIZES.keys()),
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(CONF_PARITY, default=_label_for(SERIAL_PARITIES, defaults.get(CONF_PARITY), DEFAULT_PARITY)): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=list(SERIAL_PARITIES.keys()),
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(
            CONF_STOPBITS, default=_label_for(SERIAL_STOPBITS, defaults.get(CONF_STOPBITS), DEFAULT_STOPBITS)
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=list(SERIAL_STOPBITS.keys()),
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(CONF_SLAVE_ID, default=defaults.get(CONF_SLAVE_ID, DEFAULT_SLAVE_ID)): vol.Coerce(int),
    }


def _serial_client_kwargs_from_input(user_input: dict[str, Any]) -> dict[str, Any]:
    """Return normalized serial client options from config flow input."""
    bytesize = user_input[CONF_BYTESIZE]
    if bytesize in SERIAL_BYTESIZES:
        bytesize = SERIAL_BYTESIZES[bytesize]

    parity = user_input[CONF_PARITY]
    if parity in SERIAL_PARITIES:
        parity = SERIAL_PARITIES[parity]

    stopbits = user_input[CONF_STOPBITS]
    if stopbits in SERIAL_STOPBITS:
        stopbits = SERIAL_STOPBITS[stopbits]

    return {
        "port": user_input[CONF_SERIAL_PORT],
        "baudrate": int(user_input[CONF_BAUDRATE]),
        "bytesize": bytesize,
        "parity": parity,
        "stopbits": stopbits,
        "slave_id": user_input[CONF_SLAVE_ID],
    }


class SystemairVSRConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Systemair VSR."""

    VERSION = 1
    MINOR_VERSION = 2

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._api_type: str | None = None
        self._discovered_ip: str | None = None
        self._homesolution_creds: dict[str, Any] = {}
        self._homesolution_devices: list[dict[str, Any]] = []
        self._reauth_entry_data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(
        _config_entry: config_entries.ConfigEntry,
    ) -> SystemairOptionsFlowHandler:
        """Get the options flow for this handler."""
        return SystemairOptionsFlowHandler()

    async def _validate_modbus_tcp_connection(self, user_input: dict) -> None:
        """Validate the connection to the unit via Modbus TCP."""
        profile_id = user_input.get(CONF_DEVICE_PROFILE, DEVICE_PROFILE_SAVE)
        if profile_id == DEVICE_PROFILE_AUTO:
            client = SystemairModbusClient(
                self.hass,
                host=user_input[CONF_HOST],
                port=user_input[CONF_PORT],
                slave_id=user_input[CONF_SLAVE_ID],
                framing=user_input.get(CONF_FRAMING, DEFAULT_FRAMING),
            )
            try:
                await client.start()
                outcome = await async_detect_profile(client)
            except ProfileDetectionError as err:
                msg = "cannot_auto_detect_profile"
                raise ProfileAutoDetectionFailedError(msg) from err
            finally:
                await client.stop()

            LOGGER.debug(
                "Detected profile %s (SAVE score %s, D24810 score %s)",
                outcome.profile_id,
                outcome.save_score,
                outcome.d24810_score,
            )
            user_input[CONF_DEVICE_PROFILE] = outcome.profile_id
            return

        client = SystemairModbusClient(
            self.hass,
            host=user_input[CONF_HOST],
            port=user_input[CONF_PORT],
            slave_id=user_input[CONF_SLAVE_ID],
            framing=user_input.get(CONF_FRAMING, DEFAULT_FRAMING),
            **_profile_client_kwargs(profile_id),
        )
        if not await client.test_connection():
            msg = "Failed to connect"
            raise ModbusConnectionError(msg)

    async def _validate_serial_connection(self, user_input: dict) -> None:
        """Validate the connection to the unit via Modbus Serial."""
        serial_kwargs = _serial_client_kwargs_from_input(user_input)
        profile_id = user_input.get(CONF_DEVICE_PROFILE, DEVICE_PROFILE_SAVE)

        if profile_id == DEVICE_PROFILE_AUTO:
            client = SystemairSerialClient(self.hass, **serial_kwargs)
            try:
                await client.start()
                outcome = await async_detect_profile(client)
            except ProfileDetectionError as err:
                msg = "cannot_auto_detect_profile"
                raise ProfileAutoDetectionFailedError(msg) from err
            finally:
                await client.stop()

            LOGGER.debug(
                "Detected profile %s (SAVE score %s, D24810 score %s)",
                outcome.profile_id,
                outcome.save_score,
                outcome.d24810_score,
            )
            user_input[CONF_DEVICE_PROFILE] = outcome.profile_id
            return

        client = SystemairSerialClient(
            self.hass,
            **serial_kwargs,
            **_profile_client_kwargs(profile_id),
        )
        try:
            await client.start()
            if not await client.test_connection():
                msg = "Failed to connect"
                raise ModbusConnectionError(msg)
        finally:
            await client.stop()

    async def _validate_webapi_connection(self, user_input: dict) -> dict[str, str]:
        """
        Validate the connection via Web API and return device info.

        Probes /auth/status first. If the device has a password configured,
        the supplied password is required and is verified by performing a real
        authenticated /mread of register 1131 (REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF).
        """
        client = SystemairWebApiClient(
            address=user_input[CONF_IP_ADDRESS],
            session=async_get_clientsession(self.hass),
            password=user_input.get(CONF_PASSWORD) or None,
            defer_auth_errors=False,
        )

        menu = await client.async_get_endpoint("menu")
        unit_version = await client.async_get_endpoint("unit_version")

        if client._password is not None:  # noqa: SLF001 — verifying creds before persisting
            await client._ensure_authenticated(force=True)  # noqa: SLF001
            if not await client.test_connection():
                msg = "Authenticated test read failed"
                raise SystemairApiClientCommunicationError(msg)

        LOGGER.debug("Web API at %s: MAC %s, model %s", user_input[CONF_IP_ADDRESS], menu.get("mac"), unit_version.get("MB Model"))
        return {
            "mac_address": menu["mac"],
            "model": unit_version["MB Model"],
        }

    async def _webapi_status(self, ip_address: str) -> dict[str, Any]:
        """Read /auth/status to decide whether to ask for a password."""
        client = SystemairWebApiClient(
            address=ip_address,
            session=async_get_clientsession(self.hass),
        )
        response = await client.async_get_endpoint("auth/status")
        LOGGER.debug("/auth/status on %s: %s", ip_address, response)
        return response if isinstance(response, dict) else {}

    async def _get_homesolution_devices(self, user_input: dict) -> list[dict[str, Any]]:
        """Validate HomeSolution credentials and get list of devices."""
        # We need to import here to avoid circular imports or if the library is optional
        from .systemair_api import (  # noqa: PLC0415
            SystemairAPI,
            SystemairAuthenticator,
        )
        from .systemair_api.utils.exceptions import (  # noqa: PLC0415
            AuthenticationError,
            SystemairError,
        )

        authenticator = SystemairAuthenticator(
            email=user_input[CONF_USERNAME],
            password=user_input[CONF_PASSWORD],
        )

        try:
            await self.hass.async_add_executor_job(authenticator.authenticate)
        except AuthenticationError as e:
            msg = "invalid_auth"
            raise ValueError(msg) from e
        except SystemairError as e:
            msg = "cannot_connect"
            raise ValueError(msg) from e

        api = SystemairAPI(access_token=authenticator.access_token)

        try:
            devices_response = await self.hass.async_add_executor_job(api.get_account_devices)
        except SystemairError as e:
            msg = "cannot_connect"
            raise ValueError(msg) from e

        # Logic adapted from HomeSolution coordinator
        data = devices_response.get("data", {})
        devices = []
        if "GetAccountDevices" in data:
            devices = data.get("GetAccountDevices", [])
        elif "account" in data and "devices" in data.get("account", {}):
            devices = data.get("account", {}).get("devices", [])

        LOGGER.debug(
            "HomeSolution account has %d devices: %s",
            len(devices),
            [device.get("identifier") or device.get("id") for device in devices],
        )
        if not devices:
            msg = "no_devices_found"
            raise ValueError(msg)

        return devices

    async def _validate_homesolution_reauth(self, user_input: dict[str, Any], device_id: str | None) -> None:
        """Verify refreshed credentials still expose the configured cloud device."""
        devices = await self._get_homesolution_devices(user_input)
        if device_id is None or not any(device.get("identifier") == device_id or device.get("id") == device_id for device in devices):
            msg = "Configured HomeSolution device is not available for this account"
            raise SystemairApiClientCommunicationError(msg)

    async def _async_resolve_iam(self, user_input: dict[str, Any], errors: dict[str, str]) -> dict[str, Any]:
        """
        Return the IAM fields to store for a Modbus entry.

        With an IAM address, the MAC is read from the IAM's Web API. A MAC typed
        in by hand is used as is, and must match the one the IAM reports. Older
        IAMs have no such API (their pages answer 404): there a typed MAC is
        stored unchecked, and without one the user is asked to type it.
        """
        address = (user_input.get(CONF_IAM_ADDRESS) or "").strip() or None
        typed_mac = (user_input.get(CONF_IAM_MAC) or "").strip()
        mac = device_mac(typed_mac) if typed_mac else None
        if typed_mac and mac is None:
            errors[CONF_IAM_MAC] = "invalid_mac"
            return {}

        if address is not None:
            reported = await self._async_read_iam_mac(address)
            LOGGER.debug("IAM at %s reports MAC %s (entered: %s)", address, reported, mac)
            if reported is _IAM_UNREACHABLE:
                errors[CONF_IAM_ADDRESS] = "iam_unreachable"
                return {}
            if reported is None:
                if mac is None:
                    errors[CONF_IAM_MAC] = "iam_mac_not_shared"
                    return {}
                LOGGER.debug("IAM at %s does not report its MAC, using the one entered: %s", address, mac)
            elif mac is not None and mac != reported:
                errors[CONF_IAM_MAC] = "iam_mac_mismatch"
                return {}
            else:
                mac = reported

        LOGGER.debug("Linking IAM: address %s, MAC %s", address, mac)
        return {CONF_IAM_ADDRESS: address, CONF_IAM_MAC: mac}

    async def _async_read_iam_mac(self, address: str) -> str | object | None:
        """
        Return the MAC an IAM reports, None if it doesn't report one, or _IAM_UNREACHABLE.

        A SAVECONNECT 2.0 IAM reports it at /menu. Older IAM firmware has no
        such page, which is not an error: the IAM answered.
        """
        client = SystemairWebApiClient(address=address, session=async_get_clientsession(self.hass))
        try:
            menu = await client.async_get_endpoint("menu")
        except SystemairApiClientNotFoundError as err:
            LOGGER.info("The IAM at %s does not report its MAC address (%s); it has to be entered by hand", address, err)
            return None
        except SystemairApiClientError as err:
            LOGGER.warning("Could not read the MAC address from the IAM at %s: %s", address, err)
            return _IAM_UNREACHABLE
        return device_mac(menu.get("mac") if isinstance(menu, dict) else None)

    async def async_step_user(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Handle the initial step - select API type."""
        if user_input is not None:
            _log_input("user", user_input)
            self._api_type = user_input[CONF_API_TYPE]

            if self._api_type == API_TYPE_MODBUS_TCP:
                return await self.async_step_modbus_tcp()
            if self._api_type == API_TYPE_MODBUS_SERIAL:
                return await self.async_step_modbus_serial()
            if self._api_type == API_TYPE_HOMESOLUTION:
                return await self.async_step_homesolution()
            return await self.async_step_modbus_webapi()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_API_TYPE, default=API_TYPE_MODBUS_TCP): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(value=API_TYPE_MODBUS_TCP, label="Modbus TCP"),
                                selector.SelectOptionDict(value=API_TYPE_MODBUS_WEBAPI, label="Modbus WebAPI (HTTP)"),
                                selector.SelectOptionDict(value=API_TYPE_MODBUS_SERIAL, label="Modbus Serial (RS485)"),
                                selector.SelectOptionDict(value=API_TYPE_HOMESOLUTION, label="HomeSolution (Cloud)"),
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
        )

    async def async_step_modbus_tcp(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Handle Modbus TCP configuration."""
        errors: dict[str, str] = {}
        if user_input is not None:
            _log_input("modbus_tcp", user_input)
            try:
                await self._validate_modbus_tcp_connection(user_input)
            except ProfileAutoDetectionFailedError as e:
                LOGGER.error("Failed to auto-detect Systemair profile: %s", e)
                errors["base"] = "cannot_auto_detect_profile"
            except ModbusConnectionError as e:
                LOGGER.error("Failed to connect to VSR unit: %s", e)
                errors["base"] = "cannot_connect"
            except (TimeoutError, OSError) as e:
                LOGGER.exception("Unexpected exception: %s", e)
                errors["base"] = "unknown"
            else:
                iam = await self._async_resolve_iam(user_input, errors)
                iam.update(_resolve_host_mac(user_input, errors))
            if not errors:
                unique_id = f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                user_input.update({key: value for key, value in iam.items() if value is not None})
                for key in (CONF_IAM_ADDRESS, CONF_IAM_MAC, CONF_MODBUS_HOST_MAC):
                    if user_input.get(key) is None:
                        user_input.pop(key, None)
                user_input[CONF_API_TYPE] = API_TYPE_MODBUS_TCP
                return self.async_create_entry(
                    title=user_input.get(CONF_MODEL, user_input[CONF_HOST]),
                    data=user_input,
                )

        return self.async_show_form(
            step_id="modbus_tcp",
            data_schema=vol.Schema(
                {
                    **_tcp_schema({}),
                    vol.Required(CONF_DEVICE_PROFILE, default=DEVICE_PROFILE_AUTO): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_profile_selector_options(API_TYPE_MODBUS_TCP),
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(CONF_MODEL, default=next(iter(MODEL_SPECS))): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_modbus_model_options(),
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    **_host_mac_schema(user_input or {}),
                    **_iam_schema(user_input or {}),
                }
            ),
            errors=errors,
        )

    async def async_step_modbus_serial(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Handle Modbus Serial configuration."""
        errors: dict[str, str] = {}
        if user_input is not None:
            _log_input("modbus_serial", user_input)
            try:
                await self._validate_serial_connection(user_input)
            except ProfileAutoDetectionFailedError as e:
                LOGGER.error("Failed to auto-detect Systemair profile via Serial: %s", e)
                errors["base"] = "cannot_auto_detect_profile"
            except ModbusConnectionError as e:
                LOGGER.error("Failed to connect to VSR unit via Serial: %s", e)
                errors["base"] = "cannot_connect"
            except (TimeoutError, OSError) as e:
                LOGGER.exception("Unexpected exception: %s", e)
                errors["base"] = "unknown"
            else:
                iam = await self._async_resolve_iam(user_input, errors)
                iam.update(_resolve_host_mac(user_input, errors))
            if not errors:
                unique_id = f"serial_{user_input[CONF_SERIAL_PORT]}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                user_input.update({key: value for key, value in iam.items() if value is not None})
                for key in (CONF_IAM_ADDRESS, CONF_IAM_MAC, CONF_MODBUS_HOST_MAC):
                    if user_input.get(key) is None:
                        user_input.pop(key, None)
                user_input[CONF_API_TYPE] = API_TYPE_MODBUS_SERIAL

                serial_kwargs = _serial_client_kwargs_from_input(user_input)
                user_input[CONF_BAUDRATE] = serial_kwargs["baudrate"]
                user_input[CONF_BYTESIZE] = serial_kwargs["bytesize"]
                user_input[CONF_PARITY] = serial_kwargs["parity"]
                user_input[CONF_STOPBITS] = serial_kwargs["stopbits"]

                return self.async_create_entry(
                    title=user_input.get(CONF_MODEL, f"Serial {user_input[CONF_SERIAL_PORT]}"),
                    data=user_input,
                )

        return self.async_show_form(
            step_id="modbus_serial",
            data_schema=vol.Schema(
                {
                    **_serial_schema({}),
                    vol.Required(CONF_DEVICE_PROFILE, default=DEVICE_PROFILE_AUTO): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_profile_selector_options(API_TYPE_MODBUS_SERIAL),
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(CONF_MODEL, default=next(iter(MODEL_SPECS))): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_modbus_model_options(),
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    **_host_mac_schema(user_input or {}),
                    **_iam_schema(user_input or {}),
                }
            ),
            errors=errors,
        )

    async def async_step_modbus_webapi(  # noqa: PLR0912, PLR0915
        self, user_input: dict | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle Modbus WebAPI configuration."""
        errors: dict[str, str] = {}
        require_password = False

        if user_input is not None:
            _log_input("modbus_webapi", user_input)
            ip_address = user_input.get(CONF_IP_ADDRESS, "").strip()
            try:
                status = await self._webapi_status(ip_address)
            except SystemairApiClientCommunicationError as exception:
                LOGGER.error("Cannot reach %s: %s", ip_address, exception)
                errors["base"] = "cannot_connect"
            except SystemairApiClientError as exception:
                LOGGER.exception(exception)
                errors["base"] = "unknown"
            else:
                require_password = bool(status.get("configured", False))
                if require_password and not user_input.get(CONF_PASSWORD):
                    errors["base"] = "password_required"
                else:
                    try:
                        device_info = await self._validate_webapi_connection(user_input)
                    except SystemairAuthRequiredError as exception:
                        LOGGER.error(exception)
                        errors["base"] = "password_not_set"
                    except SystemairAuthError as exception:
                        LOGGER.error(exception)
                        errors["base"] = "invalid_auth"
                    except SystemairApiClientCommunicationError as exception:
                        LOGGER.error(exception)
                        errors["base"] = "cannot_connect"
                    except SystemairApiClientError as exception:
                        LOGGER.exception(exception)
                        errors["base"] = "unknown"
                    else:
                        await self.async_set_unique_id(device_mac(device_info["mac_address"]) or device_info["mac_address"])
                        self._abort_if_unique_id_configured()

                        user_input[CONF_API_TYPE] = API_TYPE_MODBUS_WEBAPI
                        user_input[CONF_DEVICE_PROFILE] = DEVICE_PROFILE_SAVE

                        # Use device model if user didn't select one manually
                        if CONF_MODEL not in user_input or not user_input[CONF_MODEL]:
                            user_input[CONF_MODEL] = device_info.get("model", next(iter(MODEL_SPECS)))

                        # Strip empty password so we don't persist it
                        if not user_input.get(CONF_PASSWORD):
                            user_input.pop(CONF_PASSWORD, None)

                        return self.async_create_entry(
                            title=user_input[CONF_MODEL],
                            data=user_input,
                        )

        default_ip = (user_input or {}).get(CONF_IP_ADDRESS, self._discovered_ip or "")
        schema_dict: dict[Any, Any] = {
            vol.Required(CONF_IP_ADDRESS, default=default_ip): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
        }
        if require_password or (user_input is not None and CONF_PASSWORD in user_input):
            schema_dict[vol.Required(CONF_PASSWORD)] = selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            )
        else:
            schema_dict[vol.Optional(CONF_PASSWORD)] = selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            )
        schema_dict[vol.Optional(CONF_MODEL)] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=list(MODEL_SPECS.keys()),
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )

        return self.async_show_form(
            step_id="modbus_webapi",
            data_schema=vol.Schema(schema_dict),
            errors=errors,
        )

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> config_entries.ConfigFlowResult:
        """
        Handle an IAM seen on the network.

        The manifest only matches devices this integration registered with a MAC,
        so this mostly keeps the IP address of a Web API entry, or the IAM
        address of a linked Modbus entry, up to date.
        """
        mac = device_mac(discovery_info.macaddress)
        LOGGER.debug("DHCP discovery: %s at %s (%s)", mac or discovery_info.macaddress, discovery_info.ip, discovery_info.hostname)
        if mac is None:
            return self.async_abort(reason="not_supported")

        # A Modbus entry linked to this IAM or Modbus host: follow its new address.
        linked = False
        for entry in self._async_current_entries(include_ignore=False):
            if device_mac(entry.data.get(CONF_IAM_MAC)) == mac:
                linked = True
                if entry.data.get(CONF_IAM_ADDRESS) not in (None, discovery_info.ip):
                    LOGGER.debug("Linked IAM %s moved from %s to %s", mac, entry.data.get(CONF_IAM_ADDRESS), discovery_info.ip)
                    self.hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_IAM_ADDRESS: discovery_info.ip})
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
            if device_mac(entry.data.get(CONF_MODBUS_HOST_MAC)) == mac:
                linked = True
                self._async_follow_modbus_host(entry, mac, discovery_info.ip)
        if linked:
            return self.async_abort(reason="already_configured")

        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured(updates={CONF_IP_ADDRESS: discovery_info.ip})

        self._discovered_ip = discovery_info.ip
        self._api_type = API_TYPE_MODBUS_WEBAPI
        self.context["title_placeholders"] = {"name": discovery_info.ip}
        return await self.async_step_modbus_webapi()

    @callback
    def _async_follow_modbus_host(self, entry: config_entries.ConfigEntry, mac: str, ip: str) -> None:
        """Move a Modbus TCP entry to the new IP address of its Modbus host."""
        host = entry.data.get(CONF_HOST)
        # Host names resolve by themselves; serial ports are left as typed.
        if entry.data.get(CONF_API_TYPE) != API_TYPE_MODBUS_TCP or host == ip or not _is_ip_address(host):
            return
        unique_id = f"{ip}:{entry.data.get(CONF_PORT, DEFAULT_PORT)}"
        if self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id) is not None:
            LOGGER.warning("Modbus host %s moved to %s, but another Systemair entry already uses %s", mac, ip, unique_id)
            return
        LOGGER.debug("Modbus host %s moved from %s to %s", mac, host, ip)
        self.hass.config_entries.async_update_entry(entry, unique_id=unique_id, data={**entry.data, CONF_HOST: ip})
        self.hass.config_entries.async_schedule_reload(entry.entry_id)

    async def async_step_reconfigure(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:  # noqa: ARG002
        """Change the connection settings of an existing entry."""
        api_type = self._get_reconfigure_entry().data.get(CONF_API_TYPE, API_TYPE_MODBUS_TCP)
        LOGGER.debug("Reconfiguring %s (%s)", self._get_reconfigure_entry().title, api_type)
        if api_type == API_TYPE_MODBUS_SERIAL:
            return await self.async_step_reconfigure_modbus_serial()
        if api_type == API_TYPE_MODBUS_WEBAPI:
            return await self.async_step_reconfigure_modbus_webapi()
        if api_type == API_TYPE_HOMESOLUTION:
            # Cloud entries only hold credentials, which reauthentication updates.
            return self.async_abort(reason="reconfigure_not_supported")
        return await self.async_step_reconfigure_modbus_tcp()

    async def _async_finish_reconfigure(self, unique_id: str, data_updates: dict[str, Any]) -> config_entries.ConfigFlowResult:
        """Store new connection settings, refusing ones another entry already uses."""
        entry = self._get_reconfigure_entry()
        if unique_id != entry.unique_id:
            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()
        return self.async_update_reload_and_abort(entry, unique_id=unique_id, data_updates=data_updates)

    async def async_step_reconfigure_modbus_tcp(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Change host, port, device address or framing of a Modbus TCP entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            _log_input("reconfigure_modbus_tcp", user_input)
            candidate = {**entry.data, **user_input}
            try:
                await self._validate_modbus_tcp_connection(candidate)
            except ModbusConnectionError as e:
                LOGGER.error("Failed to connect to VSR unit: %s", e)
                errors["base"] = "cannot_connect"
            except (TimeoutError, OSError) as e:
                LOGGER.exception("Unexpected exception: %s", e)
                errors["base"] = "unknown"
            else:
                iam = await self._async_resolve_iam(user_input, errors)
                iam.update(_resolve_host_mac(user_input, errors))
            if not errors:
                linked = (CONF_IAM_ADDRESS, CONF_IAM_MAC, CONF_MODBUS_HOST_MAC)
                connection = {key: value for key, value in user_input.items() if key not in linked}
                return await self._async_finish_reconfigure(f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}", {**connection, **iam})

        defaults = {**entry.data, **(user_input or {})}
        return self.async_show_form(
            step_id="reconfigure_modbus_tcp",
            data_schema=vol.Schema({**_tcp_schema(defaults), **_host_mac_schema(defaults), **_iam_schema(defaults)}),
            errors=errors,
        )

    async def async_step_reconfigure_modbus_serial(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Change the serial port settings of a Modbus RS485 entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            _log_input("reconfigure_modbus_serial", user_input)
            serial_kwargs = _serial_client_kwargs_from_input(user_input)
            data_updates = {
                CONF_SERIAL_PORT: serial_kwargs["port"],
                CONF_BAUDRATE: serial_kwargs["baudrate"],
                CONF_BYTESIZE: serial_kwargs["bytesize"],
                CONF_PARITY: serial_kwargs["parity"],
                CONF_STOPBITS: serial_kwargs["stopbits"],
                CONF_SLAVE_ID: serial_kwargs["slave_id"],
            }
            try:
                await self._validate_serial_connection({**entry.data, **user_input})
            except ModbusConnectionError as e:
                LOGGER.error("Failed to connect to VSR unit via Serial: %s", e)
                errors["base"] = "cannot_connect"
            except (TimeoutError, OSError) as e:
                LOGGER.exception("Unexpected exception: %s", e)
                errors["base"] = "unknown"
            else:
                iam = await self._async_resolve_iam(user_input, errors)
                iam.update(_resolve_host_mac(user_input, errors))
            if not errors:
                return await self._async_finish_reconfigure(f"serial_{data_updates[CONF_SERIAL_PORT]}", {**data_updates, **iam})

        defaults = dict(entry.data)
        if user_input is not None:
            defaults.update(_serial_client_kwargs_from_input(user_input))
            defaults[CONF_SERIAL_PORT] = user_input[CONF_SERIAL_PORT]
            defaults[CONF_IAM_ADDRESS] = user_input.get(CONF_IAM_ADDRESS)
            defaults[CONF_IAM_MAC] = user_input.get(CONF_IAM_MAC)
            defaults[CONF_MODBUS_HOST_MAC] = user_input.get(CONF_MODBUS_HOST_MAC)
        return self.async_show_form(
            step_id="reconfigure_modbus_serial",
            data_schema=vol.Schema({**_serial_schema(defaults), **_host_mac_schema(defaults), **_iam_schema(defaults)}),
            errors=errors,
        )

    async def async_step_reconfigure_modbus_webapi(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Change the IP address or password of a Web API entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            _log_input("reconfigure_modbus_webapi", user_input)
            ip_address = user_input[CONF_IP_ADDRESS].strip()
            # An empty password field keeps the stored password.
            password = user_input.get(CONF_PASSWORD) or entry.data.get(CONF_PASSWORD)
            candidate = {**entry.data, CONF_IP_ADDRESS: ip_address, CONF_PASSWORD: password}
            try:
                status = await self._webapi_status(ip_address)
                if status.get("configured", False) and not password:
                    errors["base"] = "password_required"
                else:
                    device_info = await self._validate_webapi_connection(candidate)
            except SystemairAuthRequiredError as exception:
                LOGGER.error(exception)
                errors["base"] = "password_not_set"
            except SystemairAuthError as exception:
                LOGGER.error(exception)
                errors["base"] = "invalid_auth"
            except SystemairApiClientCommunicationError as exception:
                LOGGER.error(exception)
                errors["base"] = "cannot_connect"
            except SystemairApiClientError as exception:
                LOGGER.exception(exception)
                errors["base"] = "unknown"
            if not errors:
                await self.async_set_unique_id(device_mac(device_info["mac_address"]) or device_info["mac_address"])
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                data_updates: dict[str, Any] = {CONF_IP_ADDRESS: ip_address}
                if password:
                    data_updates[CONF_PASSWORD] = password
                return self.async_update_reload_and_abort(entry, data_updates=data_updates)

        return self.async_show_form(
            step_id="reconfigure_modbus_webapi",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_IP_ADDRESS, default=(user_input or {}).get(CONF_IP_ADDRESS, entry.data.get(CONF_IP_ADDRESS, ""))
                    ): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)),
                    vol.Optional(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> config_entries.ConfigFlowResult:
        """Trigger reauth — typically because /auth/login started rejecting the stored password."""
        LOGGER.debug("Reauthentication requested for entry %s", self.context.get("entry_id"))
        self._reauth_entry_data = dict(entry_data)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Prompt for a fresh password and verify it against the device."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()

        if user_input is not None:
            _log_input("reauth_confirm", user_input)
            merged = {**self._reauth_entry_data, CONF_PASSWORD: user_input[CONF_PASSWORD]}
            try:
                if entry.data.get(CONF_API_TYPE) == API_TYPE_HOMESOLUTION:
                    await self._validate_homesolution_reauth(merged, entry.data.get(CONF_DEVICE_ID))
                else:
                    await self._validate_webapi_connection(merged)
            except SystemairAuthRequiredError as exception:
                LOGGER.error(exception)
                errors["base"] = "password_not_set"
            except SystemairAuthError as exception:
                LOGGER.error(exception)
                errors["base"] = "invalid_auth"
            except SystemairApiClientCommunicationError as exception:
                LOGGER.error(exception)
                errors["base"] = "cannot_connect"
            except SystemairApiClientError as exception:
                LOGGER.exception(exception)
                errors["base"] = "unknown"
            except ValueError as exception:
                reason = str(exception)
                errors["base"] = reason if reason in {"invalid_auth", "cannot_connect", "no_devices_found"} else "unknown"
            else:
                self.hass.config_entries.async_update_entry(
                    entry,
                    data={**entry.data, CONF_PASSWORD: user_input[CONF_PASSWORD]},
                )
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    def _get_reauth_entry(self) -> config_entries.ConfigEntry:
        """Resolve the config entry that triggered the reauth."""
        entry_id = self.context.get("entry_id")
        if entry_id is not None:
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is not None:
                return entry
        msg = "Reauth flow has no associated config entry"
        raise RuntimeError(msg)

    async def async_step_homesolution(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Handle HomeSolution configuration."""
        errors: dict[str, str] = {}
        if user_input is not None:
            _log_input("homesolution", user_input)
            try:
                devices = await self._get_homesolution_devices(user_input)
            except ValueError as e:
                errors["base"] = str(e)
            except Exception:  # noqa: BLE001
                LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                self._homesolution_creds = user_input
                self._homesolution_devices = devices
                return await self.async_step_homesolution_device()

        return self.async_show_form(
            step_id="homesolution",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.EMAIL,
                        )
                    ),
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_homesolution_device(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Handle HomeSolution device selection."""
        if user_input is not None:
            _log_input("homesolution_device", user_input)
            device_id = user_input[CONF_DEVICE_ID]
            selected_device = next((d for d in self._homesolution_devices if (d.get("identifier") or d.get("id")) == device_id), None)

            if selected_device:
                await self.async_set_unique_id(device_id)
                self._abort_if_unique_id_configured()

                data = {
                    **self._homesolution_creds,
                    CONF_API_TYPE: API_TYPE_HOMESOLUTION,
                    CONF_DEVICE_PROFILE: DEVICE_PROFILE_SAVE,
                    CONF_DEVICE_ID: device_id,
                    CONF_MODEL: user_input[CONF_MODEL],
                }

                return self.async_create_entry(
                    title=selected_device.get("name", "Systemair Unit"),
                    data=data,
                )

        options = []
        for device in self._homesolution_devices:
            d_id = device.get("identifier") or device.get("id")
            d_name = device.get("name", d_id)
            options.append(selector.SelectOptionDict(value=d_id, label=d_name))

        return self.async_show_form(
            step_id="homesolution_device",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE_ID): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(CONF_MODEL, default="VSR 300"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=list(MODEL_SPECS),
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
        )


class SystemairOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle an options flow for Systemair."""

    @property
    def config_entry(self) -> config_entries.ConfigEntry:
        """Return the config entry for this flow."""
        return self.hass.config_entries.async_get_entry(self.handler)

    async def async_step_init(self, user_input: dict | None = None) -> config_entries.ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            current_model = self.config_entry.options.get(CONF_MODEL, self.config_entry.data.get(CONF_MODEL, "VSR 300"))
            user_input = _reset_airflow_calibration_on_model_change(user_input, current_model)
            LOGGER.debug("Saving options for %s: %s", self.config_entry.title, user_input)
            # The entry title follows the model; it's synced in async_setup_entry
            # so saving options triggers a single reload.
            return self.async_create_entry(title="", data=user_input)

        default_model = self.config_entry.options.get(CONF_MODEL, self.config_entry.data.get(CONF_MODEL, "VSR 300"))
        api_type = self.config_entry.data.get(CONF_API_TYPE)
        runtime_data = getattr(self.config_entry, "runtime_data", None)
        detected_model = getattr(runtime_data, "detected_model", None)
        profile = get_device_profile(self.config_entry.data.get(CONF_DEVICE_PROFILE))
        model_options = list(dict.fromkeys((*profile.model_options, default_model)))

        # Get current update interval & alarm options
        # WebAPI (SAVECONNECT 2.0) has these disabled by default to prevent hangs
        is_webapi = api_type == API_TYPE_MODBUS_WEBAPI
        default_update_interval = self.config_entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        default_alarm_details = self.config_entry.options.get(CONF_ENABLE_ALARM_DETAILS, default_enable_alarm_details(is_webapi=is_webapi))
        default_alarm_history = self.config_entry.options.get(CONF_ENABLE_ALARM_HISTORY, default_enable_alarm_history(is_webapi=is_webapi))

        # Base schema with model selection and update interval
        schema_dict = {
            vol.Required(CONF_MODEL, default=default_model): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=model_options,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        }

        calibration_selector = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=1,
                max=5000,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement=UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
            )
        )
        for option_key, suggested_value in _airflow_calibration_suggestions(default_model, profile, self.config_entry.options).items():
            schema_dict[vol.Optional(option_key, description={"suggested_value": suggested_value})] = calibration_selector

        if api_type != API_TYPE_HOMESOLUTION:
            schema_dict[vol.Optional(CONF_UPDATE_INTERVAL, default=default_update_interval)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=10,
                    max=120,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                    unit_of_measurement="s",
                )
            )

        # Web API specific options
        if api_type == API_TYPE_MODBUS_WEBAPI:
            default_max_registers = self.config_entry.options.get(CONF_WEB_API_MAX_REGISTERS, DEFAULT_WEB_API_MAX_REGISTERS)
            schema_dict[vol.Optional(CONF_WEB_API_MAX_REGISTERS, default=default_max_registers)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=30,
                    max=125,
                    mode=selector.NumberSelectorMode.BOX,
                )
            )

        schema_dict[vol.Optional(CONF_ENABLE_ALARM_DETAILS, default=default_alarm_details)] = selector.BooleanSelector()
        schema_dict[vol.Optional(CONF_ENABLE_ALARM_HISTORY, default=default_alarm_history)] = selector.BooleanSelector()

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema_dict),
            description_placeholders={"detected_model": detected_model or "-"},
        )
