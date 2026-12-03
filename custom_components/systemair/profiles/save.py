"""SAVE device profile."""

from __future__ import annotations

from homeassistant.const import Platform

from custom_components.systemair.const import (
    API_TYPE_HOMESOLUTION,
    API_TYPE_MODBUS_SERIAL,
    API_TYPE_MODBUS_TCP,
    API_TYPE_MODBUS_WEBAPI,
    MODEL_SPECS,
)
from custom_components.systemair.modbus import parameter_map
from custom_components.systemair.profiles.base import DeviceProfile, ProfilePowerRegisters

SAVE_READ_BLOCKS_BASE = (
    (1001, 62),
    (1101, 88),
    (1201, 74),
    (1351, 3),
    (1411, 10),
    (2001, 125),
    (2126, 24),
    (2201, 63),
    (2311, 8),
    (2401, 53),
    (2504, 18),
    (3002, 116),
    (4001, 12),
    (4101, 20),
    (6001, 7),
    (7001, 6),
    (12011, 2),
    (12101, 41),
    (12301, 17),
    (12401, 5),
    (12544, 1),
    (14001, 4),
    (14101, 5),
    (14201, 4),
    (14301, 11),
    (14381, 1),
    (15901, 10),
)

# Each alarm owns a run of 7 registers (error, alarm, clear, ..., duration).
# Only read the runs that hold the alarm states we expose. The old 125-register
# blocks started or ran into addresses the SAVE list doesn't define at all
# (15190-15300, 15357-15507, 15613-15700); a unit that answers such a read with
# an illegal-address exception loses the whole block, leaving every alarm
# sensor Unknown.
SAVE_READ_BLOCKS_ALARM_DETAILS = (
    (15016, 22),  # frost protection, defrosting, SAF RPM, EAF RPM
    (15072, 15),  # supply air temperature, extract air temperature
    (15121, 22),  # rotation guard, filter
    (15170, 8),  # CO2, low supply air temperature
    (15530, 15),  # heater overheat, fire alarm, filter warning
)

# The alarm log is 20 entries of 10 registers each, at 15701-15899.
SAVE_READ_BLOCKS_ALARM_HISTORY = (
    (15701, 100),
    (15801, 99),
)

SAVE_PROFILE = DeviceProfile(
    profile_id="save",
    name="SAVE",
    supported_api_types=(API_TYPE_MODBUS_TCP, API_TYPE_MODBUS_SERIAL, API_TYPE_MODBUS_WEBAPI, API_TYPE_HOMESOLUTION),
    supported_platforms=(
        Platform.BUTTON,
        Platform.CLIMATE,
        Platform.FAN,
        Platform.SENSOR,
        Platform.BINARY_SENSOR,
        Platform.SWITCH,
        Platform.NUMBER,
        Platform.SELECT,
    ),
    registry=parameter_map,
    read_blocks=SAVE_READ_BLOCKS_BASE,
    alarm_detail_blocks=SAVE_READ_BLOCKS_ALARM_DETAILS,
    alarm_history_blocks=SAVE_READ_BLOCKS_ALARM_HISTORY,
    test_register=parameter_map["REG_TC_SP"].register,
    model_options=tuple(MODEL_SPECS),
    power_registers=ProfilePowerRegisters(
        supply_output="REG_OUTPUT_SAF",
        extract_output="REG_OUTPUT_EAF",
        # The electric heater is PWM-driven through the TRIAC; register 2149 is its duty cycle in %.
        heater_output="REG_PWM_TRIAC_OUTPUT",
        heater_output_is_percentage=True,
    ),
)
