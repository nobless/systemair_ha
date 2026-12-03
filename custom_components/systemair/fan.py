"""Fan platform for Systemair SAVE units."""

from __future__ import annotations

import asyncio.exceptions
from typing import TYPE_CHECKING, Any, ClassVar

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.percentage import ordered_list_item_to_percentage, percentage_to_ordered_list_item

from .climate import PRESET_MODE_TO_VALUE_MAP, VALUE_TO_PRESET_MODE_MAP
from .const import (
    PRESET_MODE_AUTO,
    PRESET_MODE_AWAY,
    PRESET_MODE_CROWDED,
    PRESET_MODE_FIREPLACE,
    PRESET_MODE_HOLIDAY,
    PRESET_MODE_MANUAL,
    PRESET_MODE_REFRESH,
)
from .entity import SystemairEntity
from .fan_state import FanState, async_set_manual_fan_level, coerce_fan_level, resolve_fan_state
from .modbus import parameter_map
from .profiles import DEVICE_PROFILE_SAVE

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .coordinator import SystemairDataUpdateCoordinator
    from .data import SystemairConfigEntry

# Writable manual levels (REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF): 2 Low, 3 Normal, 4 High.
MANUAL_SPEED_LEVELS: list[int] = [2, 3, 4]
MANUAL_LEVEL_OFF = 0
# Actual levels (REG_SPEED_INDICATION_APP) 1 Minimum and 5 Maximum fold into the nearest manual step.
ACTUAL_LEVEL_TO_MANUAL = {1: 2, 2: 2, 3: 3, 4: 4, 5: 4}


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: SystemairConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the fan platform."""
    if entry.runtime_data.profile.profile_id != DEVICE_PROFILE_SAVE:
        return
    async_add_entities([SystemairFan(entry.runtime_data.coordinator)])


class SystemairFan(SystemairEntity, FanEntity):
    """Ventilation fan with Low/Normal/High speeds and user-mode presets."""

    _attr_has_entity_name = True
    _attr_translation_key = "ventilation"
    _attr_speed_count = len(MANUAL_SPEED_LEVELS)
    _attr_preset_modes: ClassVar[list[str]] = [
        PRESET_MODE_AUTO,
        PRESET_MODE_MANUAL,
        PRESET_MODE_CROWDED,
        PRESET_MODE_REFRESH,
        PRESET_MODE_FIREPLACE,
        PRESET_MODE_AWAY,
        PRESET_MODE_HOLIDAY,
    ]
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED | FanEntityFeature.PRESET_MODE | FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator: SystemairDataUpdateCoordinator) -> None:
        """Initialize the fan."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}-fan"

    @property
    def available(self) -> bool:
        """Return whether the transport exposes the manual speed control."""
        if not super().available:
            return False
        if not self._is_homesolution:
            return True
        return self.coordinator.has_modbus_data(parameter_map["REG_USERMODE_MODE"]) and self.coordinator.can_set_modbus_data(
            parameter_map["REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF"]
        )

    def _fan_state(self) -> FanState:
        fan_outputs = None
        if not self._is_homesolution:
            fan_outputs = (
                self.coordinator.get_modbus_data(parameter_map["REG_OUTPUT_SAF"]),
                self.coordinator.get_modbus_data(parameter_map["REG_OUTPUT_EAF"]),
            )
        return resolve_fan_state(
            actual_level=self.coordinator.get_modbus_data(parameter_map["REG_SPEED_INDICATION_APP"]),
            active_user_mode=self.coordinator.get_modbus_data(parameter_map["REG_USERMODE_MODE"]),
            manual_level=self.coordinator.get_modbus_data(parameter_map["REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF"]),
            fan_outputs=fan_outputs,
        )

    @property
    def is_on(self) -> bool | None:
        """Return whether the fans are running."""
        state = self._fan_state()
        if state.running is not None:
            return state.running
        level = self._current_level()
        return None if level is None else level != MANUAL_LEVEL_OFF

    def _current_level(self) -> int | None:
        """Return the actual fan level, falling back to the manual setting."""
        level = coerce_fan_level(self.coordinator.get_modbus_data(parameter_map["REG_SPEED_INDICATION_APP"]))
        if level is None:
            level = coerce_fan_level(self.coordinator.get_modbus_data(parameter_map["REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF"]))
        return level

    @property
    def percentage(self) -> int | None:
        """Return the speed as a percentage of High."""
        if self.is_on is False:
            return 0
        level = self._current_level()
        if level is None:
            return None
        manual = ACTUAL_LEVEL_TO_MANUAL.get(level)
        if manual is None:
            # Demand (6) and External (7) control have no fixed step, so the
            # supply fan output is the only honest speed. Reporting 0 here made
            # the UI show "Off" while the fans were running.
            return self._running_output_percentage()
        return ordered_list_item_to_percentage(MANUAL_SPEED_LEVELS, manual)

    def _running_output_percentage(self) -> int | None:
        """Return the supply fan output in %, at least 1 while the fans run."""
        output = self.coordinator.get_modbus_data(parameter_map["REG_OUTPUT_SAF"])
        if output is None:
            return None
        return max(1, min(100, round(float(output))))

    @property
    def preset_mode(self) -> str | None:
        """Return the active user mode."""
        mode = self.coordinator.get_modbus_data(parameter_map["REG_USERMODE_MODE"])
        if mode is None:
            return None
        return VALUE_TO_PRESET_MODE_MAP.get(int(mode), PRESET_MODE_MANUAL)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Show whether ECO mode is enabled and currently active on the unit."""
        enabled = self.coordinator.get_modbus_data(parameter_map["REG_ECO_MODE_ON_OFF"])
        active = self.coordinator.get_modbus_data(parameter_map["REG_ECO_MODE_ACTIVE"])
        if enabled is None and active is None:
            return None
        return {
            "eco_mode": None if enabled is None else bool(enabled),
            "eco_mode_active": None if active is None else bool(active),
        }

    async def _write(self, short: str, value: int) -> None:
        try:
            if short == "REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF":
                await async_set_manual_fan_level(self.coordinator, value)
            else:
                await self.coordinator.set_modbus_data(parameter_map[short], value)
        except (asyncio.exceptions.TimeoutError, ConnectionError) as exc:
            raise HomeAssistantError from exc
        finally:
            await self.coordinator.async_refresh_after_write()

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the manual speed; 0 % turns the fans off."""
        if percentage == 0:
            await self.async_turn_off()
            return
        level = percentage_to_ordered_list_item(MANUAL_SPEED_LEVELS, percentage)
        await self._write("REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF", level)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Switch the unit to a user mode."""
        await self._write("REG_USERMODE_HMI_CHANGE_REQUEST", PRESET_MODE_TO_VALUE_MAP[preset_mode])

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **_kwargs: Any,
    ) -> None:
        """Turn the fans on, optionally at a speed or in a user mode."""
        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
            return
        if percentage is not None:
            await self.async_set_percentage(percentage)
            return
        await self._write("REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF", MANUAL_SPEED_LEVELS[0])

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Stop the fans (needs "Allow Manual Fan Stop" on the unit)."""
        await self._write("REG_USERMODE_MANUAL_AIRFLOW_LEVEL_SAF", MANUAL_LEVEL_OFF)
