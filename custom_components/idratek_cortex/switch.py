"""Switch platform: OnOffLoad objects and power supply spurs."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import CortexApiError, CortexError, CortexObject
from .const import (
    DOMAIN,
    MACRO_DISABLE,
    MACRO_ENABLE,
    PSU_SPURS,
    SPUR_RELAY_PROPERTY,
    SWITCH_TYPES,
    TYPE_MACRO,
    TYPE_PSU,
    SwitchedPorts,
)
from .coordinator import CortexConfigEntry, CortexCoordinator
from .entity import CortexEntity, async_add_object_entities
from .light import _command_error

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CortexConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create a switch for each OnOffLoad and each power supply spur."""
    async_add_object_entities(
        entry,
        async_add_entities,
        lambda coordinator, obj: [
            *(
                [CortexSwitch(coordinator, obj, SWITCH_TYPES[obj.type])]
                if obj.type in SWITCH_TYPES
                else []
            ),
            *(
                [CortexMacroSwitch(coordinator, obj)]
                if obj.type == TYPE_MACRO
                else []
            ),
            *(
                CortexSpurSwitch(coordinator, obj, spur)
                for spur in range(1, PSU_SPURS + 1)
                if obj.type == TYPE_PSU
            ),
        ],
    )


class CortexSwitch(CortexEntity, SwitchEntity):
    """A Cortex OnOffLoad."""

    _attr_name = None
    _attr_device_class = SwitchDeviceClass.OUTLET

    def __init__(
        self, coordinator: CortexCoordinator, obj: CortexObject, ports: SwitchedPorts
    ) -> None:
        """Initialise the switch."""
        super().__init__(coordinator, obj)
        self._ports = ports

    @property
    def is_on(self) -> bool | None:
        """Return true when Set On (Output) is true."""
        reading = self.port(self._ports.state)
        return reading.state if reading else None

    async def _send(self, description: str, port: int) -> None:
        try:
            await self.coordinator.client.trigger(
                self._object.name, self._object.object_id, description, port
            )
        except CortexError as err:
            raise _command_error(err, self._object.name) from err
        await self.coordinator.async_confirm_command(self._object.object_id)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self._send(self._ports.on_desc, self._ports.on)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self._send(self._ports.off_desc, self._ports.off)


class CortexSpurSwitch(CortexEntity, SwitchEntity):
    """Connect or disconnect one power supply spur.

    This is the "Spur enabled" box in Cortex. Turning it off removes power from
    every module on the spur, so it is a configuration entity: Home Assistant
    leaves those out when an action targets a whole area or device.
    """

    _attr_translation_key = "spur_power"
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: CortexCoordinator, obj: CortexObject, spur: int
    ) -> None:
        """Initialise the switch."""
        super().__init__(coordinator, obj, f"spur_{spur}_power")
        self._spur = spur
        self._attr_translation_placeholders = {"spur": str(spur)}

    @property
    def is_on(self) -> bool | None:
        """Return the relay state Cortex is requesting."""
        state = self.object_state
        reading = state.spurs.get(self._spur) if state else None
        return reading.relay_requested if reading else None

    async def _set(self, on: bool) -> None:
        client = self.coordinator.client
        obj = self._object
        prop = SPUR_RELAY_PROPERTY.format(self._spur)
        error: CortexApiError | None = None
        # Cortex can apply a property write yet answer with something that is not
        # JSON, so the state read back decides success, not the reply. The second
        # form (object name) is only tried if the first changed nothing.
        for target in (obj.object_id, obj.name):
            try:
                await client.set_property(target, prop, int(on))
            except CortexApiError as err:
                error = err
            except CortexError as err:
                raise _command_error(err, obj.name) from err
            await self.coordinator.async_confirm_command(obj.object_id)
            if self.is_on is on:
                return
        if error:
            raise _command_error(error, obj.name) from error
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="spur_not_changed",
            translation_placeholders={"name": obj.name, "spur": str(self._spur)},
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Connect the spur."""
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disconnect the spur."""
        await self._set(False)


class CortexMacroSwitch(CortexEntity, SwitchEntity):
    """Enable or disable a Cortex Macro. Off by default in Home Assistant."""

    _attr_translation_key = "macro_enabled"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: CortexCoordinator, obj: CortexObject) -> None:
        """Initialise the switch."""
        super().__init__(coordinator, obj, "enabled")

    @property
    def is_on(self) -> bool | None:
        """Return the MacroEnabled property."""
        state = self.object_state
        return state.macro_enabled if state else None

    async def _send(self, port: int) -> None:
        obj = self._object
        try:
            await self.coordinator.client.press(obj.object_id, port)
        except CortexError as err:
            raise _command_error(err, obj.name) from err
        await self.coordinator.async_confirm_command(obj.object_id)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the macro."""
        await self._send(MACRO_ENABLE)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the macro."""
        await self._send(MACRO_DISABLE)
