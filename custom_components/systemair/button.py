"""Button platform for Systemair."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import LOGGER, SYSTEMAIR_TIMESTAMP_OFFSET
from .entity import SystemairEntity, homesolution_supported_descriptions, remove_unsupported_homesolution_entities
from .modbus import ModbusParameter, parameter_map
from .profiles import DEVICE_PROFILE_SAVE

if TYPE_CHECKING:
    from datetime import datetime

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .coordinator import SystemairDataUpdateCoordinator
    from .data import SystemairConfigEntry


@dataclass(kw_only=True, frozen=True)
class SystemairButtonEntityDescription(ButtonEntityDescription):
    """Describe a Systemair button and its target register."""

    registry: ModbusParameter
    writes_32bit: bool = False


ENTITY_DESCRIPTIONS: tuple[SystemairButtonEntityDescription, ...] = (
    SystemairButtonEntityDescription(
        key="reset_filter_timer",
        translation_key="reset_filter_timer",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        registry=parameter_map["REG_FILTER_REPLACEMENT_TIME_L"],
        writes_32bit=True,
    ),
    SystemairButtonEntityDescription(
        key="clear_alarms",
        translation_key="clear_alarms",
        icon="mdi:alert-remove-outline",
        entity_category=EntityCategory.CONFIG,
        registry=parameter_map["REG_ALARM_CLEAR_ALL"],
    ),
    SystemairButtonEntityDescription(
        # Writes Home Assistant's local date and time to HR 6001-6006 in one request.
        key="sync_clock",
        translation_key="sync_clock",
        icon="mdi:clock-check-outline",
        entity_category=EntityCategory.CONFIG,
        registry=parameter_map["REG_TIME_YEAR"],
    ),
)


def clock_register_values(now: datetime) -> list[int]:
    """Return the HR 6001-6006 values (year, month, day, hour, minute, second) for a local time."""
    return [now.year, now.month, now.day, now.hour, now.minute, now.second]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SystemairConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the button platform."""
    if entry.runtime_data.profile.profile_id != DEVICE_PROFILE_SAVE:
        return

    coordinator = entry.runtime_data.coordinator
    descriptions_32bit = tuple(desc for desc in ENTITY_DESCRIPTIONS if desc.writes_32bit)
    descriptions_16bit = tuple(desc for desc in ENTITY_DESCRIPTIONS if not desc.writes_32bit)
    supported_descriptions = homesolution_supported_descriptions(
        coordinator, descriptions_32bit, writable_32bit=True
    ) + homesolution_supported_descriptions(coordinator, descriptions_16bit, writable=True)
    remove_unsupported_homesolution_entities(hass, coordinator, "button", ENTITY_DESCRIPTIONS, supported_descriptions)
    async_add_entities(SystemairButton(coordinator=coordinator, entity_description=desc) for desc in supported_descriptions)


class SystemairButton(SystemairEntity, ButtonEntity):
    """Systemair button class."""

    def __init__(
        self,
        coordinator: SystemairDataUpdateCoordinator,
        entity_description: SystemairButtonEntityDescription,
    ) -> None:
        """Initialize the button class."""
        super().__init__(coordinator)
        self.entity_description = entity_description
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}-{entity_description.key}"

    @property
    def available(self) -> bool:
        """Return whether the button's write is supported by the active transport."""
        if self.entity_description.writes_32bit:
            return super().available and self.coordinator.can_set_modbus_data_32bit(self.entity_description.registry)
        return super().available and self.coordinator.can_set_modbus_data(self.entity_description.registry)

    async def async_press(self) -> None:
        """Handle the button press."""
        if self.entity_description.key == "reset_filter_timer":
            LOGGER.info("Resetting filter timer by writing current timestamp.")
            try:
                device_timestamp = int(time.time()) + SYSTEMAIR_TIMESTAMP_OFFSET
                await self.coordinator.async_set_modbus_data_32bit(self.entity_description.registry, device_timestamp)
            except Exception as exc:
                LOGGER.error("Failed to reset filter timer: %s", exc)
                raise HomeAssistantError from exc
        elif self.entity_description.key == "clear_alarms":
            LOGGER.info("Clearing all active alarms.")
            await self.coordinator.set_modbus_data(self.entity_description.registry, 1)
        elif self.entity_description.key == "sync_clock":
            values = clock_register_values(dt_util.now())
            LOGGER.info("Setting unit clock to %04d-%02d-%02d %02d:%02d:%02d", *values)
            await self.coordinator.async_set_modbus_registers(self.entity_description.registry, values)
