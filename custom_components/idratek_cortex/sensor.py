"""Sensors: Temperature, Humidity, LightLevel and power supply current."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfElectricCurrent, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import CortexObject
from .const import (
    PSU_SPURS,
    TYPE_ANALOGUE,
    TYPE_HUMIDITY,
    TYPE_LIGHTLEVEL,
    TYPE_PSU,
    TYPE_TEMPERATURE,
)
from .coordinator import CortexConfigEntry, CortexCoordinator
from .entity import CortexEntity, async_add_object_entities

PARALLEL_UPDATES = 0  # read only

# Cortex reports -1000 when a source is missing (as for HVAC setpoints).
INVALID_BELOW = -999.0


@dataclass(frozen=True, kw_only=True)
class CortexSensorDescription(SensorEntityDescription):
    """Describes which Cortex port feeds a sensor."""

    port: int


DESCRIPTIONS: dict[str, tuple[CortexSensorDescription, ...]] = {
    TYPE_TEMPERATURE: (
        CortexSensorDescription(
            key="temperature",
            name=None,  # the main feature takes the device name
            port=0,  # Temperature Output, plain degrees Celsius
            device_class=SensorDeviceClass.TEMPERATURE,
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=1,
        ),
    ),
    TYPE_HUMIDITY: (
        CortexSensorDescription(
            key="humidity",
            name=None,
            port=0,  # Humidity Output
            device_class=SensorDeviceClass.HUMIDITY,
            native_unit_of_measurement=PERCENTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=1,
        ),
        CortexSensorDescription(
            key="dewpoint",
            translation_key="dewpoint",
            port=5,  # Dewpoint Output
            device_class=SensorDeviceClass.TEMPERATURE,
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=1,
        ),
    ),
    # The Light Level Output scale is not documented (lux or an index), so no unit
    # or illuminance device class is claimed.
    TYPE_LIGHTLEVEL: (
        CortexSensorDescription(
            key="light_level",
            name=None,
            port=0,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=1,
        ),
    ),
    TYPE_PSU: (
        CortexSensorDescription(
            key="supply_current",
            translation_key="supply_current",
            port=1,  # Supply Current Output, the total of the four spurs
            device_class=SensorDeviceClass.CURRENT,
            native_unit_of_measurement=UnitOfElectricCurrent.MILLIAMPERE,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=0,
        ),
    ),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CortexConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create sensors for Temperature, Humidity and LightLevel objects."""
    async_add_object_entities(
        entry,
        async_add_entities,
        lambda coordinator, obj: [
            *(
                CortexSensor(coordinator, obj, description)
                for description in DESCRIPTIONS.get(obj.type, ())
            ),
            *(
                [CortexAnalogueSensor(coordinator, obj)]
                if obj.type == TYPE_ANALOGUE
                else []
            ),
            *(
                CortexSpurCurrentSensor(coordinator, obj, spur)
                for spur in range(1, PSU_SPURS + 1)
                if obj.type == TYPE_PSU
            ),
        ],
    )


class CortexSensor(CortexEntity, SensorEntity):
    """A sensor backed by one Cortex output port."""

    entity_description: CortexSensorDescription

    def __init__(
        self,
        coordinator: CortexCoordinator,
        obj: CortexObject,
        description: CortexSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, obj, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        """Return the port value, or None when the source is missing."""
        reading = self.port(self.entity_description.port)
        if reading is None or reading.value is None or reading.value < INVALID_BELOW:
            return None
        return reading.value


class CortexAnalogueSensor(CortexEntity, SensorEntity):
    """A Cortex AnalogueSignal: its Scaled Level.

    Cortex does not report the unit, so only signals named as temperatures are
    given one.
    """

    _attr_name = None
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: CortexCoordinator, obj: CortexObject) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, obj, "level")
        if "temperature" in obj.name.casefold():
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    @property
    def native_value(self) -> float | None:
        """Return the scaled level, or None when the source is missing."""
        reading = self.port(2)
        if reading is None or reading.value is None or reading.value < INVALID_BELOW:
            return None
        return reading.value


class CortexSpurCurrentSensor(CortexEntity, SensorEntity):
    """Current drawn on one power supply spur."""

    _attr_translation_key = "spur_current"
    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.MILLIAMPERE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(
        self, coordinator: CortexCoordinator, obj: CortexObject, spur: int
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, obj, f"spur_{spur}_current")
        self._spur = spur
        self._attr_translation_placeholders = {"spur": str(spur)}

    @property
    def native_value(self) -> float | None:
        """Return the spur current in mA."""
        state = self.object_state
        reading = state.spurs.get(self._spur) if state else None
        return reading.current if reading else None
