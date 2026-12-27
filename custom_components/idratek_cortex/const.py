"""Constants and the Cortex port dispatch table for Idratek Cortex."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging

DOMAIN = "idratek_cortex"
LOGGER = logging.getLogger(__package__)

MANUFACTURER = "Idratek"

CONF_SCAN_INTERVAL = "scan_interval"
DEFAULT_PORT = 80
DEFAULT_SCAN_INTERVAL = 60  # seconds; webhooks give near-instant updates
MIN_SCAN_INTERVAL = 15
MAX_SCAN_INTERVAL = 900
REQUEST_TIMEOUT = 15
DEFAULT_DIM_STEP = 10  # percent, the same step as Cortex's own dimmer inputs
MAX_CONCURRENT_REQUESTS = 4

# Cortex convention: -1000 means "not configured / disabled".
DISABLED_SENTINEL = -1000.0

# After a value-carrying push is applied, re-read the object once to confirm.
CONFIRM_DELAY = 2.0  # seconds
# Cortex answers a command before its ports show the result (under 0.3 s observed).
COMMAND_SETTLE = 0.5  # seconds

DEFAULT_UPDATE_INTERVAL = timedelta(seconds=DEFAULT_SCAN_INTERVAL)

# Object types
TYPE_DIMMER = "IdratekDimmer1"
TYPE_LIGHT = "Light"
TYPE_HOMEEASY_LIGHT = "HomeEasyLight"
TYPE_ONOFFLOAD = "OnOffLoad"
TYPE_HVAC = "HVAC"
TYPE_HEATZONE = "HeatZone"
TYPE_HOUSE = "House"
TYPE_ROOM = "Room"
TYPE_MOTION = "Motion"
TYPE_DOOR = "Door"
TYPE_TEMPERATURE = "Temperature"
TYPE_HUMIDITY = "Humidity"
TYPE_LIGHTLEVEL = "LightLevel"
TYPE_PSU = "IntelligentPowerSupply"
TYPE_BOILER = "Boiler"
TYPE_ANALOGUE = "AnalogueSignal"
TYPE_MACRO = "Macro"
TYPE_REMOTE = "RemoteControlHandset"

# Macro In ports (live port list).
MACRO_START, MACRO_ENABLE, MACRO_DISABLE = 0, 8, 9
# A remote's In ports are its learned commands, apart from these.
REMOTE_NON_COMMANDS = frozenset(
    {
        "Learn Handset",
        "Stop Learning",
        "Speak local",
        "Speak broadcast",
        "Display local",
        "Display broadcast",
    }
)
PSU_SPURS = 4  # feeds on an Intelligent Power Supply (Cortex help)
# Writable property per spur, "1" on and "0" off. Not in the Cortex help: taken
# from the property handler in CortexW10.exe. The In ports only manage re-powering.
SPUR_RELAY_PROPERTY = "RelayState{}"


@dataclass(frozen=True, slots=True)
class SwitchedPorts:
    """Port numbers for an on/off style object (light, plug)."""

    state: int  # output port whose State is true when on
    on: int  # input port: turn on
    off: int  # input port: turn off
    on_desc: str = "Turn on"  # case-sensitive port description used by named triggers
    off_desc: str = "Turn off"
    level: int | None = None  # ValueOut port holding 0-100 dim level
    set_level: int | None = None  # ValueIn port that sets 0-100 dim level
    set_level_desc: str = "Set Dimmer ON Value"


# Verified against the live port list (GET /Objects.json/<id>).
# A dimmer's brightness is its "On Level"; setting it does not turn the lamp on.
DIMMER_PORTS = SwitchedPorts(
    state=15,
    on=5,
    off=6,
    on_desc="Turn On",
    off_desc="Turn Off",
    level=13,
    set_level=10,
    set_level_desc="Set Dimmer ON Value",
)
LIGHT_PORTS = SwitchedPorts(state=15, on=5, off=6, on_desc="Turn On", off_desc="Turn Off")
ONOFFLOAD_PORTS = SwitchedPorts(state=16, on=1, off=2)

LIGHT_TYPES: dict[str, SwitchedPorts] = {
    TYPE_DIMMER: DIMMER_PORTS,
    TYPE_LIGHT: LIGHT_PORTS,
    TYPE_HOMEEASY_LIGHT: LIGHT_PORTS,  # identical layout to Light
}
SWITCH_TYPES: dict[str, SwitchedPorts] = {TYPE_ONOFFLOAD: ONOFFLOAD_PORTS}


@dataclass(frozen=True, slots=True)
class HvacPorts:
    """Port numbers for the Cortex HVAC object."""

    room_temp: int = 0  # ValueIn, degrees C (float)
    mode_off: int = 6
    mode_heat: int = 7
    mode_cool: int = 8
    mode_auto: int = 9
    heat_demand: int = 17  # Out, State true while heating
    cool_demand: int = 18  # Out, State true while cooling
    set_heat_setpoint: int = 31  # ValueIn, temporary heating setpoint
    set_cool_setpoint: int = 32  # ValueIn, temporary cooling setpoint
    heat_setpoint: int = 46  # ValueOut
    cool_setpoint: int = 47  # ValueOut, -1000 = cooling disabled
    mode_descriptions: tuple[tuple[int, str], ...] = (
        (6, "Mode Off"),
        (7, "Mode Heating"),
        (8, "Mode Cooling"),
        (9, "Mode Auto"),
    )


HVAC_PORTS = HvacPorts()

# HVAC "HVACMode" property values (Cortex help: Cortex API JSON, Properties).
HVAC_MODE_PROPERTY = "HVACMode"
HVAC_MODE_OFF, HVAC_MODE_HEAT, HVAC_MODE_COOL, HVAC_MODE_AUTO = 0, 1, 2, 3

# Ports that the coordinator reads for each object type.
READ_PORTS: dict[str, tuple[int, ...]] = {
    TYPE_DIMMER: (15, 13),  # 15 on (State), 13 level 0-100
    TYPE_LIGHT: (15,),
    TYPE_HOMEEASY_LIGHT: (15,),
    TYPE_ONOFFLOAD: (16,),
    TYPE_HVAC: (0, 17, 18, 46, 47),
    TYPE_ROOM: (2, 8),  # 2 occupied (raw), 8 delayed occupied
    TYPE_MOTION: (0,),  # 0 motion output
    TYPE_DOOR: (2,),  # 2 door output, true = open
    TYPE_TEMPERATURE: (0,),  # 0 Temperature Output, plain degrees Celsius
    TYPE_HUMIDITY: (0, 5),  # 0 Humidity Output (%), 5 Dewpoint Output (degrees Celsius)
    TYPE_LIGHTLEVEL: (0, 1),  # 0 Light Level Output (scale unknown), 1 Dark Output (true = dark)
    # 0 Tamper switch, 1 Supply Current Output (mA), 11 Mains Power Loss
    TYPE_PSU: (0, 1, 11),
    TYPE_HEATZONE: (2,),  # 2 Set State (Output), true = valve open
    TYPE_BOILER: (2,),  # 2 Set State (Output), true = boiler on
    TYPE_ANALOGUE: (2,),  # 2 Scaled Level, in the units set up in Cortex
    TYPE_MACRO: (),  # state is the MacroEnabled property
    TYPE_REMOTE: (),  # state is the list of command ports
}

# Ports worth pushing from a Cortex Web API Client, with their Cortex descriptions.
# HVAC is intentionally absent: several of its values change together, so use id only.
PUSH_PORTS: dict[str, tuple[tuple[int, str], ...]] = {
    TYPE_ROOM: ((2, "Occupied state output"), (8, "Delayed occupied state output")),
    TYPE_MOTION: ((0, "Output"),),
    TYPE_DOOR: ((2, "Door output state"),),
    TYPE_TEMPERATURE: ((0, "Temperature Output"),),
    TYPE_HUMIDITY: ((0, "Humidity Output"),),
    TYPE_LIGHTLEVEL: ((0, "Light Level Output"), (1, "Dark Output")),
    TYPE_LIGHT: ((15, "Set On (Output)"),),
    TYPE_HOMEEASY_LIGHT: ((15, "Set On (Output)"),),
    TYPE_ONOFFLOAD: ((16, "Set On (Output)"),),
    TYPE_DIMMER: ((15, "Set On (Output)"), (13, "Set Level (Output)")),
    TYPE_HEATZONE: ((2, "Set State (Output)"),),
    TYPE_BOILER: ((2, "Set State (Output)"),),
    TYPE_ANALOGUE: ((2, "Scaled Level"),),
}

# Pushed values on these ports are decimals, so the Cortex tag keeps its decimal places.
DECIMAL_PUSH_PORTS = frozenset(
    {(TYPE_TEMPERATURE, 0), (TYPE_HUMIDITY, 0), (TYPE_LIGHTLEVEL, 0), (TYPE_ANALOGUE, 2)}
)

SUPPORTED_TYPES = frozenset(READ_PORTS)

# How often the Cortex object list is re-read to find added, renamed or removed objects.
OBJECT_SCAN_INTERVAL = 300  # seconds
