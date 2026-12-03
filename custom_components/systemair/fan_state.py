"""Resolve actual SAVE fan state independently from fan commands."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Any

from homeassistant.components.climate.const import FAN_HIGH, FAN_LOW, FAN_MEDIUM, FAN_OFF

from .modbus import parameter_map

if TYPE_CHECKING:
    from .coordinator import SystemairDataUpdateCoordinator

MANUAL_USER_MODE = 1
# REG_USERMODE_HMI_CHANGE_REQUEST value that switches the unit to Manual.
MANUAL_MODE_REQUEST = 2
MAX_ACTUAL_FAN_LEVEL = 7
# Supply fan output (%) at or below which demand control maps to Low, then Medium.
# Actual levels with no fixed step: 6 Demand, 7 External.
OUTPUT_DRIVEN_LEVELS = (6, 7)
OUTPUT_LOW_MAX = 100 / 3
OUTPUT_MEDIUM_MAX = 200 / 3
FAN_LEVEL_TO_MODE = {
    0: FAN_OFF,
    1: FAN_LOW,
    2: FAN_LOW,
    3: FAN_MEDIUM,
    4: FAN_HIGH,
    5: FAN_HIGH,
}


@dataclass(frozen=True)
class FanState:
    """Actual running state and its writable Climate fan-mode projection."""

    running: bool | None
    fan_mode: str | None


def coerce_fan_level(value: Any) -> int | None:
    """Return a canonical actual fan level when the value is valid."""
    try:
        numeric_value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not isfinite(numeric_value) or not numeric_value.is_integer():
        return None
    level = int(numeric_value)
    return level if 0 <= level <= MAX_ACTUAL_FAN_LEVEL else None


def fan_mode_from_level(level: int | None) -> str | None:
    """Project an actual SAVE level onto the writable Climate fan modes."""
    return FAN_LEVEL_TO_MODE.get(level)


def _coerce_output(value: Any) -> float | None:
    """Return a numeric fan output without inventing an unavailable zero."""
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def resolve_fan_state(
    *,
    actual_level: Any,
    active_user_mode: Any,
    manual_level: Any,
    fan_outputs: tuple[Any, Any] | None = None,
) -> FanState:
    """Resolve running and discrete fan mode from actual transport readback."""
    actual = coerce_fan_level(actual_level)
    try:
        user_mode = int(float(active_user_mode))
    except (TypeError, ValueError):
        user_mode = None

    effective_level = actual
    if effective_level is None and user_mode == MANUAL_USER_MODE:
        effective_level = coerce_fan_level(manual_level)

    running: bool | None = None
    if fan_outputs is not None:
        outputs = tuple(_coerce_output(output) for output in fan_outputs)
        if any(output is not None and output > 0 for output in outputs):
            running = True
        elif all(output is not None and output == 0 for output in outputs):
            running = False
        elif all(output is None for output in outputs) and effective_level is not None:
            running = effective_level > 0
    elif effective_level is not None:
        running = effective_level > 0

    if running is False:
        return FanState(running=False, fan_mode=FAN_OFF)

    fan_mode = fan_mode_from_level(effective_level)
    if effective_level in OUTPUT_DRIVEN_LEVELS and running and fan_outputs is not None:
        # Demand (6) and External (7) control have no fixed step: show the
        # step nearest the supply fan output instead of a blank fan mode.
        fan_mode = _fan_mode_from_output(_coerce_output(fan_outputs[0]))
    return FanState(running=running, fan_mode=fan_mode)


def _fan_mode_from_output(output: float | None) -> str | None:
    """Return the Low/Medium/High step whose third of 0-100 % holds the output."""
    if output is None:
        return None
    if output <= OUTPUT_LOW_MAX:
        return FAN_LOW
    if output <= OUTPUT_MEDIUM_MAX:
        return FAN_MEDIUM
    return FAN_HIGH


async def async_set_manual_fan_level(coordinator: SystemairDataUpdateCoordinator, level: int) -> None:
    """
    Run the fans at a manual level, leaving Auto or a timed mode first.

    The unit only uses REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF in Manual mode, so
    writing it alone in Auto changes nothing on the fans.
    """
    mode = coordinator.get_modbus_data(parameter_map["REG_USERMODE_MODE"])
    if mode is None or int(mode) != MANUAL_USER_MODE:
        await coordinator.set_modbus_data(parameter_map["REG_USERMODE_HMI_CHANGE_REQUEST"], MANUAL_MODE_REQUEST)
    await coordinator.set_modbus_data(parameter_map["REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF"], level)
