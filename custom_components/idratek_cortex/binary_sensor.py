"""Binary sensors: occupancy, motion, door, dark, heating and power supply."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import CortexObject
from .const import (
    PSU_SPURS,
    TYPE_BOILER,
    TYPE_DOOR,
    TYPE_HEATZONE,
    TYPE_LIGHTLEVEL,
    TYPE_MOTION,
    TYPE_PSU,
    TYPE_ROOM,
)
from .coordinator import CortexConfigEntry, CortexCoordinator
from .entity import CortexEntity, async_add_object_entities

PARALLEL_UPDATES = 0  # read only


@dataclass(frozen=True, kw_only=True)
class CortexBinarySensorDescription(BinarySensorEntityDescription):
    """Describes which Cortex port feeds a binary sensor."""

    port: int


DESCRIPTIONS: dict[str, tuple[CortexBinarySensorDescription, ...]] = {
    TYPE_ROOM: (
        CortexBinarySensorDescription(
            key="occupied",
            name=None,  # the main feature takes the device name
            port=2,
            device_class=BinarySensorDeviceClass.OCCUPANCY,
        ),
        CortexBinarySensorDescription(
            key="occupied_delayed",
            translation_key="occupied_delayed",
            port=8,
            device_class=BinarySensorDeviceClass.OCCUPANCY,
        ),
    ),
    TYPE_MOTION: (
        CortexBinarySensorDescription(
            key="motion",
            name=None,
            port=0,
            device_class=BinarySensorDeviceClass.MOTION,
        ),
    ),
    # Door output state: true means open, which matches the door device class.
    TYPE_DOOR: (
        CortexBinarySensorDescription(
            key="door",
            name=None,
            port=2,
            device_class=BinarySensorDeviceClass.DOOR,
        ),
    ),
    # Dark Output: true means dark, so there is no matching device class (light is inverted).
    TYPE_LIGHTLEVEL: (
        CortexBinarySensorDescription(key="dark", translation_key="dark", port=1),
    ),
    TYPE_HEATZONE: (
        CortexBinarySensorDescription(
            key="valve",
            name=None,
            port=2,
            device_class=BinarySensorDeviceClass.OPENING,
        ),
    ),
    TYPE_BOILER: (
        CortexBinarySensorDescription(
            key="boiler",
            name=None,
            port=2,
            device_class=BinarySensorDeviceClass.RUNNING,
        ),
    ),
    # Both use the port State: Mains Power Loss reports Value 100 while State is false.
    TYPE_PSU: (
        CortexBinarySensorDescription(
            key="mains_power_loss",
            translation_key="mains_power_loss",
            port=11,
            device_class=BinarySensorDeviceClass.PROBLEM,
        ),
        CortexBinarySensorDescription(
            key="tamper",
            translation_key="tamper",
            port=0,
            device_class=BinarySensorDeviceClass.TAMPER,
        ),
    ),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CortexConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create binary sensors for rooms, motion sensors and doors."""
    async_add_object_entities(
        entry,
        async_add_entities,
        lambda coordinator, obj: [
            *(
                CortexBinarySensor(coordinator, obj, description)
                for description in DESCRIPTIONS.get(obj.type, ())
            ),
            *(
                CortexSpurFaultSensor(coordinator, obj, spur)
                for spur in range(1, PSU_SPURS + 1)
                if obj.type == TYPE_PSU
            ),
        ],
    )


class CortexBinarySensor(CortexEntity, BinarySensorEntity):
    """A binary sensor backed by one Cortex output port."""

    entity_description: CortexBinarySensorDescription

    def __init__(
        self,
        coordinator: CortexCoordinator,
        obj: CortexObject,
        description: CortexBinarySensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, obj, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the port State."""
        reading = self.port(self.entity_description.port)
        return reading.state if reading else None


class CortexSpurFaultSensor(CortexEntity, BinarySensorEntity):
    """On when a power supply spur has a current or bus fault."""

    _attr_translation_key = "spur_fault"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(
        self, coordinator: CortexCoordinator, obj: CortexObject, spur: int
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, obj, f"spur_{spur}_fault")
        self._spur = spur
        self._attr_translation_placeholders = {"spur": str(spur)}

    @property
    def is_on(self) -> bool | None:
        """Return true if either fault is set, None if neither can be read."""
        state = self.object_state
        if not state or not (reading := state.spurs.get(self._spur)):
            return None
        faults = (reading.current_fault, reading.bus_fault)
        if any(faults):
            return True
        return None if None in faults else False

    @property
    def extra_state_attributes(self) -> dict[str, bool | None]:
        """Say which fault it is, and whether Cortex wants the spur powered."""
        state = self.object_state
        reading = state.spurs.get(self._spur) if state else None
        if reading is None:
            return {}
        return {
            "current_fault": reading.current_fault,
            "bus_fault": reading.bus_fault,
            "relay_requested": reading.relay_requested,
        }
