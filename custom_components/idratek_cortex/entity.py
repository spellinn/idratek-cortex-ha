"""Base entity for Idratek Cortex."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import CortexObject, PortReading
from .const import DOMAIN, MANUFACTURER
from .coordinator import CortexConfigEntry, CortexCoordinator, CortexObjectState


@callback
def async_add_object_entities(
    entry: CortexConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    factory: Callable[[CortexCoordinator, CortexObject], Iterable[Entity]],
) -> None:
    """Add entities for current Cortex objects, and for any that appear later."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        new = [obj for oid, obj in coordinator.objects.items() if oid not in known]
        if not new:
            return
        known.update(obj.object_id for obj in new)
        async_add_entities([e for obj in new for e in factory(coordinator, obj)])

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class CortexEntity(CoordinatorEntity[CortexCoordinator]):
    """Entity bound to one port group of one Cortex object."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: CortexCoordinator, obj: CortexObject, key: str = "main"
    ) -> None:
        """Initialise with a stable unique ID: <entry>_<object id>_<key>."""
        super().__init__(coordinator)
        self._initial_object = obj
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{obj.object_id}_{key}"
        hub = dr.async_get(coordinator.hass).async_get_device_by_identifier(
            (DOMAIN, entry_id), entry_id
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{obj.object_id}")},
            manufacturer=MANUFACTURER,
            model=obj.type,
            name=obj.name,
            via_device_id=hub.id if hub else None,
            serial_number=obj.object_id,
        )

    @property
    def _object(self) -> CortexObject:
        """The latest definition, so a rename in Cortex reaches commands."""
        return self.coordinator.objects.get(
            self._initial_object.object_id, self._initial_object
        )

    @property
    def object_state(self) -> CortexObjectState | None:
        """Latest readings for this object."""
        return self.coordinator.data.get(self._object.object_id)

    def port(self, number: int) -> PortReading | None:
        """Return the reading for a port, if polled."""
        state = self.object_state
        return state.ports.get(number) if state else None

    @property
    def available(self) -> bool:
        """Entity is available while the object is present in the last update."""
        return super().available and self.object_state is not None
