"""Button platform: feed motion into Cortex Room objects."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import CortexError, CortexObject
from .const import DOMAIN, TYPE_ROOM
from .coordinator import CortexConfigEntry, CortexCoordinator
from .entity import CortexEntity, async_add_object_entities
from .light import _command_error

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class CortexButtonDescription(ButtonEntityDescription):
    """Describes which Cortex In port a button pulses."""

    port: int
    port_description: str  # must match the Cortex port description


ROOM_BUTTONS = (
    CortexButtonDescription(
        key="report_motion",
        translation_key="report_motion",
        port=0,
        port_description="Motion input and other PIR detectors",
    ),
    # Cortex help warns this can conflict with other room logic, so it is opt-in.
    CortexButtonDescription(
        key="clear_occupied",
        translation_key="clear_occupied",
        port=15,
        port_description="Clear Occupied",
        entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CortexConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the hub rescan button and the buttons for each Room."""
    async_add_entities([CortexRescanButton(entry.runtime_data)])
    async_add_object_entities(
        entry,
        async_add_entities,
        lambda coordinator, obj: [
            CortexRoomButton(coordinator, obj, description)
            for description in ROOM_BUTTONS
            if obj.type == TYPE_ROOM
        ],
    )


class CortexRescanButton(CoordinatorEntity[CortexCoordinator], ButtonEntity):
    """Re-read the Cortex object list now, instead of waiting for the next scan."""

    _attr_has_entity_name = True
    _attr_translation_key = "rescan_objects"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: CortexCoordinator) -> None:
        """Attach the button to the Cortex hub device."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_rescan_objects"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry_id)})

    @property
    def available(self) -> bool:
        """Stay usable after a failed update."""
        return True

    async def async_press(self) -> None:
        """Scan for objects, then read them."""
        try:
            await self.coordinator.async_scan_objects()
        except CortexError as err:
            raise _command_error(err) from err
        await self.coordinator.async_refresh()


class CortexRoomButton(CortexEntity, ButtonEntity):
    """Pulse one input port of a Cortex Room."""

    entity_description: CortexButtonDescription

    def __init__(
        self,
        coordinator: CortexCoordinator,
        obj: CortexObject,
        description: CortexButtonDescription,
    ) -> None:
        """Initialise the button."""
        super().__init__(coordinator, obj, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """Send the pulse, then re-read the room."""
        try:
            await self.coordinator.client.trigger(
                self._object.name,
                self._object.object_id,
                self.entity_description.port_description,
                self.entity_description.port,
            )
        except CortexError as err:
            raise _command_error(err, self._object.name) from err
        self.coordinator.schedule_refresh(self._object.object_id)
