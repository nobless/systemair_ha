"""API clients for Systemair VSR ventilation units: Modbus TCP, RS485 and the IAM Web API."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import time
from abc import ABC, abstractmethod
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, NoReturn
from urllib.parse import unquote

import aiohttp
import async_timeout
import orjson
from homeassistant.components.modbus import async_get_temporary_unit, async_get_unit
from homeassistant.exceptions import HomeAssistantError
from modbus_connection import (
    GatewayTargetError,
    ModbusExceptionError,
    ModbusProtocolError,
    ModbusSerialParams,
    ModbusTcpParams,
    ModbusTimeoutError,
    ServerDeviceBusyError,
)
from modbus_connection import ModbusConnectionError as LinkConnectionError

from .const import FRAMING_RTU_OVER_TCP, FRAMING_TCP, LOGGER
from .profiles.save import SAVE_PROFILE

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from modbus_connection import ModbusUnit

    from .modbus import ModbusParameter
    from .profiles.base import ReadBlock

__all__ = [
    "ModbusConnectFailedError",
    "ModbusConnectionError",
    "SystemairApiClientCommunicationError",
    "SystemairApiClientError",
    "SystemairAuthError",
    "SystemairAuthExpiredError",
    "SystemairAuthRequiredError",
    "SystemairClientBase",
    "SystemairModbusClient",
    "SystemairSerialClient",
    "SystemairWebApiClient",
]

# Plain-text status strings the IAM firmware returns instead of JSON.
# See the device-served scripts.js (>=IAM 1.4.0): ERROR, WRITE TMO, READ TMO,
# RESPONSE TMO, EMPTY, MB DISCONNECTED, OK.
_FIRMWARE_TRANSIENT_ERRORS = frozenset({"WRITE TMO", "READ TMO", "RESPONSE TMO", "EMPTY"})

WEB_API_MAX_REGISTERS_PER_REQUEST = 70
# Pause between /mread chunks; SAVECONNECT 2.0 gateways answer "MB DISCONNECTED"
# or time out when large batches arrive back to back.
WEB_API_INTER_CHUNK_DELAY = 0.25

# Number of consecutive auth failures (rejected /auth/login or post-reauth
# session-expired) tolerated by the WebAPI client before we surface the error
# to Home Assistant and trigger the reauth flow. Mirrors AUTH_FAILURE_THRESHOLD
# in homesolution.py — at the default 60s poll interval this is ~20 min of
# transient-tolerance before the user is prompted.
AUTH_FAILURE_THRESHOLD = 20

READ_BLOCKS_BASE = list(SAVE_PROFILE.read_blocks)
READ_BLOCKS_ALARM_DETAILS = list(SAVE_PROFILE.alarm_detail_blocks)
READ_BLOCKS_ALARM_HISTORY = list(SAVE_PROFILE.alarm_history_blocks)


class ModbusConnectionError(Exception):
    """Custom exception for connection errors."""


class ModbusConnectFailedError(ModbusConnectionError):
    """The transport could not be opened at all (unit unreachable)."""


class ModbusNoResponseError(ModbusConnectionError):
    """The link is up but the unit did not answer (powered off, wrong address or line settings)."""


class SystemairApiClientError(Exception):
    """Exception to indicate a general API error."""


class SystemairApiClientCommunicationError(
    SystemairApiClientError,
):
    """Exception to indicate a communication error."""


class SystemairApiClientNotFoundError(SystemairApiClientCommunicationError):
    """The device answered, but has no such page (HTTP 404), so retrying won't help."""


class SystemairAuthError(SystemairApiClientError):
    """The IAM rejected the supplied password (HTTP 4xx from /auth/login)."""


class SystemairAuthRequiredError(SystemairApiClientError):
    """The IAM has no password configured yet — user must set one in the device UI."""


class _SessionExpiredError(Exception):
    """Internal signal: the current request hit an unauthenticated response."""


class SystemairAuthExpiredError(SystemairApiClientError):
    """Raised when authentication has failed enough times to require user reauth."""


class SystemairClientBase(ABC):
    """Base class for Systemair API clients."""

    @abstractmethod
    async def test_connection(self) -> bool:
        """Test connection to the device."""

    @abstractmethod
    async def write_register(self, address_1based: int, value: int) -> None:
        """Write a single holding register."""

    @abstractmethod
    async def write_registers_32bit(self, address_1based: int, value: int) -> None:
        """Write a 32-bit value across two registers."""

    async def write_registers(self, address_1based: int, values: list[int]) -> None:
        """Write consecutive holding registers, one request per register by default."""
        for offset, value in enumerate(values):
            await self.write_register(address_1based + offset, value)

    @abstractmethod
    async def get_all_data(
        self,
        *,
        enable_alarm_details: bool = True,
        enable_alarm_history: bool = False,
    ) -> dict[str, Any]:
        """Get all data from device."""


def _resolve_profile_defaults(
    *,
    read_blocks: tuple[ReadBlock, ...] | None,
    alarm_detail_blocks: tuple[ReadBlock, ...] | None,
    alarm_history_blocks: tuple[ReadBlock, ...] | None,
    test_register: int | None,
) -> tuple[tuple[ReadBlock, ...], tuple[ReadBlock, ...], tuple[ReadBlock, ...], int]:
    """Resolve optional profile settings without treating explicit falsy overrides as missing."""
    return (
        read_blocks if read_blocks is not None else SAVE_PROFILE.read_blocks,
        alarm_detail_blocks if alarm_detail_blocks is not None else SAVE_PROFILE.alarm_detail_blocks,
        alarm_history_blocks if alarm_history_blocks is not None else SAVE_PROFILE.alarm_history_blocks,
        test_register if test_register is not None else SAVE_PROFILE.test_register,
    )


def _build_register_chunks(parameters: list[ModbusParameter], max_per_chunk: int) -> tuple[list[list[int]], dict[int, int]]:
    """
    Group one-based register addresses into /mread chunks.

    Addresses are de-duplicated and sorted. Both halves of a 32-bit value are
    kept in the same chunk so they are always read from the same snapshot.
    Returns the chunks and a map from each paired address to its partner.
    """
    partners: dict[int, int] = {}
    for param in parameters:
        if param.combine_with_32_bit:
            partners[param.register] = param.combine_with_32_bit
            partners[param.combine_with_32_bit] = param.register

    units: list[list[int]] = []
    seen: set[int] = set()
    for address in sorted({param.register for param in parameters}):
        if address in seen:
            continue
        unit = [address]
        seen.add(address)
        partner = partners.get(address)
        if partner is not None and partner not in seen:
            unit.append(partner)
            seen.add(partner)
        units.append(unit)

    chunks: list[list[int]] = []
    current: list[int] = []
    for unit in units:
        if current and len(current) + len(unit) > max(max_per_chunk, 2):
            chunks.append(current)
            current = []
        current.extend(unit)
    if current:
        chunks.append(current)
    return chunks, partners


def _extract_chunk_data(result: Any, chunk: list[int], partners: dict[int, int]) -> dict[str, Any]:
    """Return a chunk's values keyed like Modbus TCP data, dropping half-read 32-bit pairs."""
    data = {str(key): value for key, value in (result or {}).items()}
    for address in chunk:
        partner = partners.get(address)
        if partner is None:
            continue
        if str(address - 1) not in data or str(partner - 1) not in data:
            data.pop(str(address - 1), None)
            data.pop(str(partner - 1), None)
    return data


class _SystemairUnitClient(SystemairClientBase):
    """
    Talk to a Systemair unit over a Modbus unit handed out by Home Assistant.

    The ``modbus`` integration owns the connection and shares it with any other
    integration on the same gateway or RS485 bus, so requests to every device
    on it are serialized behind one lock. With a config entry the unit is held
    until the entry unloads; without one (config flow) it is held between
    ``start()`` and ``stop()`` only.
    """

    _max_retries = 5
    # A unit that doesn't answer at all usually won't on the next try either,
    # and every timeout holds the shared bus for the whole timeout.
    _max_timeouts = 2
    _base_delay = 0.2

    def __init__(  # noqa: PLR0913
        self,
        hass: HomeAssistant,
        params: ModbusTcpParams | ModbusSerialParams,
        slave_id: int,
        *,
        entry: ConfigEntry | None,
        timeout: float,
        read_blocks: tuple[tuple[int, int], ...] | None,
        alarm_detail_blocks: tuple[tuple[int, int], ...] | None,
        alarm_history_blocks: tuple[tuple[int, int], ...] | None,
        test_register: int | None,
    ) -> None:
        """Initialize the client."""
        self.hass = hass
        self.params = params
        self.slave_id = slave_id
        self._entry = entry
        self._timeout = timeout
        self.read_blocks, self.alarm_detail_blocks, self.alarm_history_blocks, self.test_register = _resolve_profile_defaults(
            read_blocks=read_blocks,
            alarm_detail_blocks=alarm_detail_blocks,
            alarm_history_blocks=alarm_history_blocks,
            test_register=test_register,
        )
        self._unit: ModbusUnit | None = None
        self._temporary_hold: contextlib.AsyncExitStack | None = None

    @property
    def endpoint(self) -> str:
        """Return a readable description of the link, for logs."""
        return str(self.params.endpoint)

    async def start(self) -> None:
        """
        Take a unit on the shared connection. This performs no I/O.

        Raises ModbusConnectionError when the device is already in use by
        another integration over different link settings.
        """
        if self._unit is not None:
            return
        try:
            if self._entry is not None:
                unit = async_get_unit(self.hass, self._entry, self.params, self.slave_id)
            else:
                stack = contextlib.AsyncExitStack()
                unit = await stack.enter_async_context(async_get_temporary_unit(self.hass, self.params, self.slave_id))
                self._temporary_hold = stack
        except HomeAssistantError as err:
            msg = f"The Modbus device at {self.endpoint} is already in use with different settings: {err}"
            raise ModbusConnectionError(msg) from err
        unit.require_timeout(self._timeout)
        self._unit = unit
        LOGGER.debug(
            "Using Modbus unit %s via %s (timeout %ss, %s hold)",
            self.slave_id,
            self.params,
            self._timeout,
            "config entry" if self._entry is not None else "temporary",
        )

    async def stop(self) -> None:
        """
        Give up the unit.

        A config entry's hold is released by Home Assistant when the entry
        unloads; a config flow's hold is released here.
        """
        if self._unit is not None:
            LOGGER.debug("Releasing Modbus unit %s on %s", self.slave_id, self.endpoint)
        self._unit = None
        if self._temporary_hold is not None:
            stack, self._temporary_hold = self._temporary_hold, None
            await stack.aclose()

    async def test_connection(self) -> bool:
        """Read the profile's test register to validate the connection."""
        started_here = self._unit is None
        LOGGER.debug("Testing connection to unit %s on %s by reading register %s", self.slave_id, self.endpoint, self.test_register)
        try:
            await self.start()
            values = await self.read_registers(self.test_register, 1)
        except (TimeoutError, ModbusConnectionError) as err:
            LOGGER.error("Failed to connect during test: %s", err)
            return False
        else:
            LOGGER.debug("Connection test to %s succeeded, register %s = %s", self.endpoint, self.test_register, values)
            return True
        finally:
            if started_here:
                await self.stop()

    async def _execute(self, description: str, request: Callable[[ModbusUnit], Awaitable[Any]]) -> Any:
        """Run one request, retrying while the unit is busy or the link drops."""
        if self._unit is None:
            msg = "Client is not running. Call start() first."
            raise ModbusConnectionError(msg)

        timeouts = 0
        for attempt in range(self._max_retries):
            delay = self._base_delay * (2**attempt)
            was_connected = self._unit.connected
            if not was_connected:
                LOGGER.debug("Link to %s is not open; %s will open it", self.endpoint, description)
            try:
                return await request(self._unit)
            except ModbusTimeoutError as err:
                timeouts += 1
                if timeouts >= self._max_timeouts:
                    LOGGER.debug("Giving up on %s after %d timeouts: %s", description, timeouts, err)
                    msg = f"No response from unit {self.slave_id} at {self.endpoint} on {description}: {err}"
                    raise ModbusNoResponseError(msg) from err
                LOGGER.debug("Timeout during %s (attempt %d/%d): %s. Retrying...", description, attempt + 1, self._max_retries, err)
            except (ServerDeviceBusyError, GatewayTargetError) as err:
                LOGGER.debug(
                    "Device busy/unresponsive (%s) on %s (attempt %d/%d). Retrying in %.2fs...",
                    err,
                    description,
                    attempt + 1,
                    self._max_retries,
                    delay,
                )
                await asyncio.sleep(delay)
            except ModbusExceptionError as err:
                LOGGER.debug("Unit %s answered %s with a Modbus exception: %r", self.slave_id, description, err)
                msg = f"Unrecoverable Modbus error on {description}: {err}"
                raise ModbusConnectionError(msg) from err
            except (LinkConnectionError, ModbusProtocolError, TimeoutError, OSError) as err:
                if not was_connected and isinstance(err, (LinkConnectionError, OSError)) and not isinstance(err, TimeoutError):
                    # The link could not be opened at all; retrying here only
                    # multiplies the connect timeout for every remaining block.
                    LOGGER.debug("Could not open the link to %s for %s: %r", self.endpoint, description, err)
                    msg = f"Could not connect to the Systemair unit at {self.endpoint}: {err}"
                    raise ModbusConnectFailedError(msg) from err
                LOGGER.warning(
                    "Connection error during %s (attempt %d/%d): %s. Retrying in %.2fs...",
                    description,
                    attempt + 1,
                    self._max_retries,
                    err,
                    delay,
                )
                await asyncio.sleep(delay)

        msg = f"Failed to execute Modbus {description} after {self._max_retries} attempts."
        raise ModbusConnectionError(msg)

    async def read_registers(self, address_1based: int, count: int = 1) -> list[int]:
        """Read one-based holding registers."""
        values = await self._execute(
            f"read of {count} at {address_1based}",
            lambda unit: unit.read_holding_registers(address=address_1based - 1, count=count),
        )
        LOGGER.debug("Unit %s registers %s-%s: %s", self.slave_id, address_1based, address_1based + count - 1, values)
        return values

    async def write_register(self, address_1based: int, value: int) -> None:
        """Write a single one-based holding register."""
        LOGGER.debug("Writing %s to register %s on unit %s", value, address_1based, self.slave_id)
        await self._execute(f"write at {address_1based}", lambda unit: unit.write_register(address=address_1based - 1, value=value))
        LOGGER.debug("Write of register %s accepted", address_1based)

    async def write_registers(self, address_1based: int, values: list[int]) -> None:
        """Write consecutive one-based holding registers in one request."""
        values = list(values)
        LOGGER.debug("Writing %s to registers starting at %s on unit %s", values, address_1based, self.slave_id)
        await self._execute(
            f"write of {len(values)} at {address_1based}",
            lambda unit: unit.write_registers(address=address_1based - 1, values=values),
        )
        LOGGER.debug("Write of %d registers at %s accepted", len(values), address_1based)

    async def write_registers_32bit(self, address_1based: int, value: int) -> None:
        """Write a 32-bit value across two registers, low word first."""
        LOGGER.debug("Writing 32-bit value %s to registers %s-%s", value, address_1based, address_1based + 1)
        await self.write_registers(address_1based, [value & 0xFFFF, (value >> 16) & 0xFFFF])

    async def get_all_data(
        self,
        *,
        enable_alarm_details: bool = True,
        enable_alarm_history: bool = False,
    ) -> dict[str, Any]:
        """Read all required data blocks and assemble the result."""
        read_blocks = list(self.read_blocks)
        if enable_alarm_details:
            read_blocks.extend(self.alarm_detail_blocks)
        if enable_alarm_history:
            read_blocks.extend(self.alarm_history_blocks)

        all_registers: dict[str, int] = {}
        has_successful_read = False
        failed_blocks = 0
        started = time.monotonic()
        LOGGER.debug("Reading %d register blocks from unit %s on %s: %s", len(read_blocks), self.slave_id, self.endpoint, read_blocks)
        for start, count in read_blocks:
            try:
                registers = await self.read_registers(start, count)
            except ModbusConnectFailedError as err:
                # Don't spend a connect timeout on every remaining block.
                msg = f"Failed to read data from the device: {err}"
                raise ModbusConnectionError(msg) from err
            except ModbusNoResponseError as err:
                if not has_successful_read:
                    # Nothing answered yet: the unit is off or misconfigured, so
                    # don't hold the shared bus for a timeout per remaining block.
                    msg = f"Failed to read data from the device: {err}"
                    raise ModbusConnectionError(msg) from err
                LOGGER.error("Failed to read block %s: %s", start, err)
                failed_blocks += 1
                continue
            except ModbusConnectionError as err:
                # Other blocks may still be readable.
                LOGGER.error("Failed to read block %s: %s", start, err)
                failed_blocks += 1
                continue

            has_successful_read = True
            for offset, reg_val in enumerate(registers):
                all_registers[str(start - 1 + offset)] = reg_val

        if not has_successful_read:
            msg = "Failed to read any data blocks from the device."
            raise ModbusConnectionError(msg)

        LOGGER.debug(
            "Read %d registers in %d/%d blocks from %s in %.3fs",
            len(all_registers),
            len(read_blocks) - failed_blocks,
            len(read_blocks),
            self.endpoint,
            time.monotonic() - started,
        )
        return all_registers


class SystemairModbusClient(_SystemairUnitClient):
    """A Systemair unit reached over Modbus TCP, or RTU frames over TCP."""

    def __init__(  # noqa: PLR0913
        self,
        hass: HomeAssistant,
        host: str,
        port: int,
        slave_id: int,
        timeout: float = 5,
        *,
        entry: ConfigEntry | None = None,
        read_blocks: tuple[tuple[int, int], ...] | None = None,
        alarm_detail_blocks: tuple[tuple[int, int], ...] | None = None,
        alarm_history_blocks: tuple[tuple[int, int], ...] | None = None,
        test_register: int | None = None,
        framing: str = FRAMING_TCP,
    ) -> None:
        """Initialize the Modbus TCP client."""
        # RTU over TCP: raw RTU frames (with CRC) over a TCP socket, as used by
        # transparent RS485-to-Ethernet converters without a Modbus gateway mode.
        framer = "rtu" if framing == FRAMING_RTU_OVER_TCP else None
        super().__init__(
            hass,
            ModbusTcpParams(host=host, port=port, framer=framer),
            slave_id,
            entry=entry,
            timeout=timeout,
            read_blocks=read_blocks,
            alarm_detail_blocks=alarm_detail_blocks,
            alarm_history_blocks=alarm_history_blocks,
            test_register=test_register,
        )


class SystemairSerialClient(_SystemairUnitClient):
    """A Systemair unit reached over Modbus RTU on an RS485 port."""

    def __init__(  # noqa: PLR0913, PLR0917 -- serial settings intentionally support positional arguments for compatibility.
        self,
        hass: HomeAssistant,
        port: str,
        baudrate: int = 9600,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: int = 1,
        slave_id: int = 1,
        *,
        entry: ConfigEntry | None = None,
        read_blocks: tuple[tuple[int, int], ...] | None = None,
        alarm_detail_blocks: tuple[tuple[int, int], ...] | None = None,
        alarm_history_blocks: tuple[tuple[int, int], ...] | None = None,
        test_register: int | None = None,
    ) -> None:
        """Initialize the Modbus serial client."""
        super().__init__(
            hass,
            ModbusSerialParams(device=port, baudrate=baudrate, bytesize=bytesize, parity=parity, stopbits=stopbits),
            slave_id,
            entry=entry,
            timeout=10,
            read_blocks=read_blocks,
            alarm_detail_blocks=alarm_detail_blocks,
            alarm_history_blocks=alarm_history_blocks,
            test_register=test_register,
        )


class SystemairWebApiClient(SystemairClientBase):
    """
    Systemair Web API Client for Modbus WebAPI.

    Handles the IP-pinned session auth introduced in IAM firmware 1.4.x:
    POST /auth/login with {"password": ...}, after which /mread and /mwrite
    accept requests from the same source IP. Older firmware that exposes the
    Modbus endpoints without auth still works when ``password`` is None.
    """

    def __init__(
        self,
        address: str,
        session: aiohttp.ClientSession,
        max_registers_per_request: int = WEB_API_MAX_REGISTERS_PER_REQUEST,
        password: str | None = None,
        *,
        defer_auth_errors: bool = True,
    ) -> None:
        """
        Systemair API Client.

        ``defer_auth_errors`` controls whether transient-looking auth failures
        (rejected login, post-reauth session-expired) are suppressed below the
        AUTH_FAILURE_THRESHOLD count. Long-lived clients owned by the coordinator
        want this on; one-shot clients used by the config flow want it off so
        wrong-password errors surface immediately.
        """
        self._address = address
        self._session = session
        self._lock = asyncio.Lock()
        self._max_registers_per_request = int(max_registers_per_request)
        self._password = password
        self._auth_lock = asyncio.Lock()
        self._authenticated = False
        self._defer_auth_errors = defer_auth_errors
        self._consecutive_auth_failures = 0
        # Error from the last targeted poll when only some chunks failed.
        self.last_read_error: Exception | None = None
        self.read_blocks = SAVE_PROFILE.read_blocks
        self.alarm_detail_blocks = SAVE_PROFILE.alarm_detail_blocks
        self.alarm_history_blocks = SAVE_PROFILE.alarm_history_blocks
        LOGGER.debug(
            "Web API client for %s: up to %d registers per request, password %s",
            address,
            self._max_registers_per_request,
            "set" if password is not None else "not set",
        )

    @property
    def address(self) -> str:
        """Return the device address."""
        return self._address

    def set_password(self, password: str | None) -> None:
        """Update the stored password and force re-auth on the next request."""
        self._password = password
        self._authenticated = False
        LOGGER.debug("Web API password for %s updated; next request logs in again", self._address)

    async def async_test_connection(self) -> Any:
        """Test connection to API (legacy method for compatibility)."""
        return await self.test_connection()

    async def test_connection(self) -> bool:
        """
        Test connection to the device.

        Validates an authenticated read of a known register so we surface
        invalid-password problems here rather than during the first poll.
        """
        LOGGER.debug("Testing Web API connection to %s", self._address)
        try:
            if self._password is not None:
                await self._ensure_authenticated(force=True)
                await self._api_wrapper(
                    method="get",
                    url=f"http://{self._address}/mread?{{%221130%22:1}}",
                    expects_data=True,
                )
            else:
                await self._api_wrapper(method="get", url=f"http://{self._address}/mread?{{}}")
        except (SystemairApiClientError, SystemairApiClientCommunicationError) as e:
            LOGGER.error("Failed to connect during test: %s", e)
            return False
        else:
            LOGGER.debug("Web API connection test to %s succeeded", self._address)
            return True

    async def async_get_endpoint(self, endpoint: str) -> Any:
        """Get information from the API."""
        return await self._api_wrapper(method="get", url=f"http://{self._address}/{endpoint}")

    async def async_get_data(self, reg: list[ModbusParameter]) -> Any:
        """Read modbus registers."""
        async with self._lock:
            all_data: dict[str, Any] = {}
            errors: list[SystemairApiClientError] = []
            succeeded = 0
            self.last_read_error = None
            chunks, partners = _build_register_chunks(reg, self._max_registers_per_request)
            started = time.monotonic()
            LOGGER.debug("Reading %d registers from %s in %d chunks", sum(len(chunk) for chunk in chunks), self._address, len(chunks))

            for chunk_idx, chunk in enumerate(chunks):
                if chunk_idx:
                    await asyncio.sleep(WEB_API_INTER_CHUNK_DELAY)
                query_params = ",".join(f"%22{address - 1}%22:1" for address in chunk)
                url = f"http://{self._address}/mread?{{{query_params}}}"
                try:
                    result = await self._api_wrapper(method="get", url=url, expects_data=True)
                except (SystemairAuthError, SystemairAuthExpiredError, SystemairAuthRequiredError):
                    raise
                except SystemairApiClientError as err:
                    # Keep the chunks that did answer; the coordinator decides how
                    # long values from failed chunks may stay cached.
                    LOGGER.warning("WebAPI chunk starting at register %s failed: %s", chunk[0], err)
                    errors.append(err)
                    continue
                succeeded += 1
                all_data.update(_extract_chunk_data(result, chunk, partners))

            if chunks and not succeeded:
                msg = f"Failed to read any WebAPI chunk: {errors[-1]}"
                raise ModbusConnectionError(msg) from errors[-1]
            self.last_read_error = errors[-1] if errors else None
            LOGGER.debug(
                "Read %d registers in %d/%d chunks from %s in %.3fs",
                len(all_data),
                succeeded,
                len(chunks),
                self._address,
                time.monotonic() - started,
            )
            return all_data

    async def async_set_data(self, registry: ModbusParameter, value: int) -> Any:
        """Write data to the API."""
        LOGGER.debug("Writing %s to register %s (%s) via Web API", value, registry.register, registry.short)
        async with self._lock:
            query_params = f"%22{registry.register - 1}%22:{value}"
            url = f"http://{self._address}/mwrite?{{{query_params}}}"
            return await self._api_wrapper(method="get", url=url, expects_data=True)

    async def write_register(self, address_1based: int, value: int) -> None:
        """Write a single holding register (compatibility with Modbus TCP client)."""
        LOGGER.debug("Writing %s to register %s via Web API", value, address_1based)
        async with self._lock:
            query_params = f"%22{address_1based - 1}%22:{value}"
            url = f"http://{self._address}/mwrite?{{{query_params}}}"
            await self._api_wrapper(method="get", url=url, expects_data=True)

    async def write_registers_32bit(self, address_1based: int, value: int) -> None:
        """Write a 32-bit value across two registers (compatibility with Modbus TCP client)."""
        async with self._lock:
            low_word = value & 0xFFFF
            high_word = (value >> 16) & 0xFFFF
            LOGGER.debug(
                "Writing 32-bit value %s to registers %s-%s via Web API (low %s, high %s)",
                value,
                address_1based,
                address_1based + 1,
                low_word,
                high_word,
            )

            # Write both registers: low word first, then high word
            query_params = f"%22{address_1based - 1}%22:{low_word},%22{address_1based}%22:{high_word}"
            url = f"http://{self._address}/mwrite?{{{query_params}}}"
            await self._api_wrapper(method="get", url=url, expects_data=True)

    async def write_registers(self, address_1based: int, values: list[int]) -> None:
        """Write consecutive holding registers in one request."""
        LOGGER.debug("Writing %s to registers starting at %s via Web API", values, address_1based)
        async with self._lock:
            query_params = ",".join(f"%22{address_1based - 1 + offset}%22:{value}" for offset, value in enumerate(values))
            url = f"http://{self._address}/mwrite?{{{query_params}}}"
            await self._api_wrapper(method="get", url=url, expects_data=True)

    async def get_all_data(
        self,
        *,
        enable_alarm_details: bool = True,
        enable_alarm_history: bool = False,
    ) -> dict[str, Any]:
        """Get all data from device (compatibility with Modbus TCP client)."""
        async with self._lock:
            read_blocks = list(self.read_blocks)
            if enable_alarm_details:
                read_blocks.extend(self.alarm_detail_blocks)
            if enable_alarm_history:
                read_blocks.extend(self.alarm_history_blocks)

            started = time.monotonic()
            LOGGER.debug("Reading %d register blocks from %s: %s", len(read_blocks), self._address, read_blocks)
            tasks = []
            for start, count in read_blocks:
                tasks.append(self._read_block(start, count))

            results = await asyncio.gather(*tasks, return_exceptions=True)

            # Auth failures from any block must escape — partial-data with a
            # silent reauth-pending state would mask a real problem.
            for result in results:
                if isinstance(result, SystemairAuthError | SystemairAuthExpiredError | SystemairAuthRequiredError):
                    raise result

            all_registers = {}
            has_successful_read = False

            for i, result in enumerate(results):
                start_addr_1based, _ = read_blocks[i]
                if isinstance(result, Exception):
                    LOGGER.error("Failed to read block %s: %s", start_addr_1based, result)
                    continue

                has_successful_read = True
                all_registers.update(result)

            if not has_successful_read:
                msg = "Failed to read any data blocks from the device."
                raise ModbusConnectionError(msg)

            LOGGER.debug(
                "Read %d registers in %d blocks from %s in %.3fs",
                len(all_registers),
                len(read_blocks),
                self._address,
                time.monotonic() - started,
            )
            return all_registers

    async def _read_block(self, start: int, count: int) -> dict[str, Any]:
        """Read a single block of registers, splitting into smaller chunks if needed to avoid URL length limit."""
        all_data = {}

        # Split large blocks into smaller chunks to avoid 414 URI Too Long error
        chunks_needed = int((count + self._max_registers_per_request - 1) // self._max_registers_per_request)

        for chunk_idx in range(chunks_needed):
            if chunk_idx:
                await asyncio.sleep(WEB_API_INTER_CHUNK_DELAY)
            chunk_start = start + (chunk_idx * self._max_registers_per_request)
            chunk_count = min(self._max_registers_per_request, count - (chunk_idx * self._max_registers_per_request))

            # Build list of registers for this chunk
            regs = [chunk_start - 1 + offset for offset in range(chunk_count)]

            # Build query params
            query_params = ",".join(f"%22{reg}%22:1" for reg in regs)
            url = f"http://{self._address}/mread?{{{query_params}}}"

            try:
                result = await self._api_wrapper(method="get", url=url, expects_data=True)
                # Convert result to match Modbus TCP format (string keys)
                all_data.update({str(k): v for k, v in result.items()})
            except (SystemairAuthError, SystemairAuthExpiredError, SystemairAuthRequiredError):
                raise
            except SystemairApiClientError as e:
                msg = f"Failed to read block chunk starting at {chunk_start}: {e}"
                raise ModbusConnectionError(msg) from e

        return all_data

    async def _ensure_authenticated(self, *, force: bool = False) -> None:
        """
        Log in to /auth/login if a password is configured and we're not already authed.

        No-op when ``self._password`` is None (older firmware that doesn't gate
        the Modbus endpoints). Raises ``SystemairAuthRequiredError`` if the
        device reports no password is configured yet, ``SystemairAuthError``
        if the supplied password is rejected.
        """
        if self._password is None:
            return

        async with self._auth_lock:
            if self._authenticated and not force:
                return

            status_url = f"http://{self._address}/auth/status"
            try:
                async with async_timeout.timeout(10):
                    response = await self._session.get(status_url)
                    status_payload = await response.json(content_type=None)
            except (TimeoutError, aiohttp.ClientError, ValueError, orjson.JSONDecodeError) as exception:
                msg = f"Failed to query /auth/status: {exception}"
                raise SystemairApiClientCommunicationError(msg) from exception

            LOGGER.debug("/auth/status on %s: %s", self._address, status_payload)
            if not status_payload.get("configured", False):
                msg = "No password is configured on the device. Set one in the IAM web UI first."
                raise SystemairAuthRequiredError(msg)

            LOGGER.debug("Logging in to %s (forced: %s)", self._address, force)

            login_url = f"http://{self._address}/auth/login"
            try:
                async with async_timeout.timeout(10):
                    response = await self._session.post(
                        login_url,
                        json={"password": self._password},
                        headers={"Content-Type": "application/json"},
                    )
            except (TimeoutError, aiohttp.ClientError) as exception:
                msg = f"Failed to POST /auth/login: {exception}"
                raise SystemairApiClientCommunicationError(msg) from exception

            if response.status >= HTTPStatus.BAD_REQUEST:
                self._authenticated = False
                body = await response.text()
                LOGGER.debug(
                    "/auth/login on %s rejected: HTTP %s body=%r",
                    self._address,
                    response.status,
                    body,
                )
                msg = f"Device rejected password (HTTP {response.status})"
                self._raise_auth_failure(SystemairAuthError(msg))

            self._authenticated = True
            self._consecutive_auth_failures = 0
            LOGGER.debug("Authenticated against %s", self._address)

    def _raise_auth_failure(self, exc: SystemairAuthError) -> NoReturn:
        """
        Either suppress the auth failure as a transient comm error or surface it.

        Tracks consecutive failures on the client. Below AUTH_FAILURE_THRESHOLD,
        the failure is re-raised as ``SystemairApiClientCommunicationError`` so
        the coordinator treats it as a regular ``UpdateFailed`` (transient) and
        keeps polling. Once the threshold is crossed (or the client was built
        with ``defer_auth_errors=False``), the original exception is re-raised
        as ``SystemairAuthExpiredError`` so the coordinator triggers
        ``ConfigEntryAuthFailed`` and Home Assistant prompts the user to reauth.
        """
        self._consecutive_auth_failures += 1
        if not self._defer_auth_errors:
            raise exc
        if self._consecutive_auth_failures >= AUTH_FAILURE_THRESHOLD:
            LOGGER.error(
                "Auth failed %d times in a row against %s; surfacing reauth: %s",
                self._consecutive_auth_failures,
                self._address,
                exc,
            )
            msg = f"Authentication failed {self._consecutive_auth_failures} times: {exc}"
            raise SystemairAuthExpiredError(msg) from exc
        LOGGER.warning(
            "Auth failure %d/%d against %s; treating as transient: %s",
            self._consecutive_auth_failures,
            AUTH_FAILURE_THRESHOLD,
            self._address,
            exc,
        )
        msg = f"Auth failure (attempt {self._consecutive_auth_failures}/{AUTH_FAILURE_THRESHOLD}): {exc}"
        raise SystemairApiClientCommunicationError(msg) from exc

    async def _parse_response(
        self,
        response: aiohttp.ClientResponse,
        *,
        retry: bool,
        expects_data: bool,
    ) -> Any:
        """
        Parse the response.

        Raises ``_SessionExpiredError`` when the device replies with a payload that
        looks like an unauthenticated rejection (literal body ``ERROR`` or an
        empty ``{}`` for a request that asked for register data). The caller
        in ``_api_wrapper`` reacts by re-running ``_ensure_authenticated``
        once and retrying.
        """
        response_body = await response.text()
        stripped = response_body.strip() if response_body else ""
        LOGGER.debug("Response (HTTP %s): %.500s", getattr(response, "status", "?"), stripped)

        if getattr(response, "status", None) == HTTPStatus.NOT_FOUND:
            # Older IAM firmware has no such endpoint; asking again gets the same page.
            msg = f"{response.url} not found (HTTP 404)"
            raise SystemairApiClientNotFoundError(msg)

        if not stripped:
            LOGGER.warning("Received empty response from device")
            if not retry:
                msg = "Empty response from device"
                raise SystemairApiClientCommunicationError(msg)
            await asyncio.sleep(1)
            return None

        if "MB DISCONNECTED" in response_body:
            LOGGER.debug("Received 'MB DISCONNECTED', retrying...")
            if not retry:
                msg = "MB DISCONNECTED"
                raise SystemairApiClientCommunicationError(msg)
            await asyncio.sleep(1)
            return None

        if stripped == "ERROR" and self._password is not None:
            # Generic firmware error; on session-gated endpoints this is also
            # the response we get when the IP is no longer authenticated, so
            # let _api_wrapper try a forced re-auth before giving up.
            msg_0 = "Device returned ERROR"
            raise _SessionExpiredError(msg_0)

        if stripped == "ERROR" or stripped in _FIRMWARE_TRANSIENT_ERRORS:
            # Without a password there is no session to expire, so ERROR is
            # just a generic firmware failure, not an auth problem.
            LOGGER.debug("Received firmware transient error '%s', retrying...", stripped)
            if not retry:
                msg = stripped
                raise SystemairApiClientCommunicationError(msg)
            await asyncio.sleep(1)
            return None

        if "OK" in response_body:
            return response_body

        try:
            payload = await response.json(content_type=None)
        except (ValueError, orjson.JSONDecodeError) as e:
            LOGGER.warning("Failed to parse JSON response. Body: %s", response_body)
            if not retry:
                msg = f"Invalid JSON response: {e}"
                raise SystemairApiClientCommunicationError(msg) from e
            await asyncio.sleep(1)
            return None

        if expects_data and isinstance(payload, dict) and not payload and self._password is not None:
            # The caller asked for register data but the server returned `{}`.
            # That's how the firmware responds to /mread when the source IP is
            # not authenticated.
            msg_0 = "Empty register payload — likely session expired"
            raise _SessionExpiredError(msg_0)

        return payload

    async def _api_wrapper(  # noqa: PLR0912, PLR0915
        self,
        method: str,
        url: str,
        data: dict | None = None,
        headers: dict | None = None,
        *,
        expects_data: bool = False,
    ) -> Any:
        """
        Get information from the API with robust retry logic.

        ``expects_data=True`` enables session-expiry detection: when the device
        replies with ``ERROR`` or an empty ``{}`` body, this forces a fresh
        ``/auth/login`` and retries the request once.
        """
        max_retries = 5
        base_delay = 0.2
        reauth_attempts = 0

        if expects_data:
            await self._ensure_authenticated()

        debug = LOGGER.isEnabledFor(logging.DEBUG)
        for attempt in range(max_retries):
            try:
                async with async_timeout.timeout(10):
                    if debug:
                        LOGGER.debug("%s %s (attempt %d/%d)", method.upper(), unquote(url), attempt + 1, max_retries)
                    response = await self._session.request(
                        method=method,
                        url=url,
                        headers=headers,
                        json=data,
                    )
                    parsed_response = await self._parse_response(
                        response,
                        retry=attempt < max_retries - 1,
                        expects_data=expects_data,
                    )

                    if parsed_response is None:
                        # MB DISCONNECTED - retry with exponential backoff
                        delay = base_delay * (2**attempt)
                        LOGGER.debug(
                            "Device disconnected on attempt %d/%d. Retrying in %.2fs...",
                            attempt + 1,
                            max_retries,
                            delay,
                        )
                        await asyncio.sleep(delay)
                        continue

                    self._consecutive_auth_failures = 0
                    return parsed_response

            except _SessionExpiredError as exception:
                # Try to re-authenticate at most once per request, then retry.
                if self._password is None or reauth_attempts >= 1:
                    msg = f"Device returned an unauthenticated response: {exception}"
                    self._raise_auth_failure(SystemairAuthError(msg))
                reauth_attempts += 1
                LOGGER.debug("Session looks expired against %s — re-authenticating", self._address)
                await self._ensure_authenticated(force=True)
                continue

            except TimeoutError as exception:
                if attempt < max_retries - 1:
                    delay = base_delay * (2**attempt)
                    LOGGER.debug(
                        "Timeout on attempt %d/%d: %s. Retrying in %.2fs...",
                        attempt + 1,
                        max_retries,
                        exception,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                msg = f"Timeout error after {max_retries} attempts - {exception}"
                raise SystemairApiClientCommunicationError(msg) from exception

            except (aiohttp.ClientError, socket.gaierror) as exception:
                if attempt < max_retries - 1:
                    delay = base_delay * (2**attempt)
                    LOGGER.debug(
                        "Connection error on attempt %d/%d: %s. Retrying in %.2fs...",
                        attempt + 1,
                        max_retries,
                        exception,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                msg = f"Connection error after {max_retries} attempts - {exception}"
                raise SystemairApiClientCommunicationError(msg) from exception

            except SystemairApiClientNotFoundError:
                raise

            except SystemairApiClientCommunicationError:
                # Retry communication errors (MB DISCONNECTED, empty response, invalid JSON)
                if attempt < max_retries - 1:
                    delay = base_delay * (2**attempt)
                    LOGGER.debug(
                        "Communication error on attempt %d/%d. Retrying in %.2fs...",
                        attempt + 1,
                        max_retries,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                raise

            except (SystemairAuthError, SystemairAuthExpiredError, SystemairAuthRequiredError):
                raise

            except Exception as exception:  # pylint: disable=broad-except
                LOGGER.error("Unexpected error during API request: %s", exception, exc_info=True)
                msg = f"Unexpected error - {exception}"
                raise SystemairApiClientError(msg) from exception

        msg = f"Failed to execute API request after {max_retries} attempts"
        raise SystemairApiClientError(msg)
