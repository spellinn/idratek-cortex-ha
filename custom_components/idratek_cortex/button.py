"""Button platform: feed motion into Cortex Room objects."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import CortexError, CortexObject
from .const import TYPE_ROOM
from .coordinator import CortexConfigEntry, CortexCoordinator
from .entity import CortexEntity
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
    """Create the buttons for each Room."""
    coordinator = entry.runtime_data
    async_add_entities(
        CortexRoomButton(coordinator, obj, description)
        for obj in coordinator.objects.values()
        if obj.type == TYPE_ROOM
        for description in ROOM_BUTTONS
    )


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
