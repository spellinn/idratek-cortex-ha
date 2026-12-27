"""DataUpdateCoordinator for Idratek Cortex."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from datetime import timedelta
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    CortexAuthError,
    CortexClient,
    CortexConnectionError,
    CortexError,
    CortexObject,
    PortReading,
)
from .const import (
    COMMAND_SETTLE,
    CONFIRM_DELAY,
    DECIMAL_PUSH_PORTS,
    DIMMER_PORTS,
    DOMAIN,
    HVAC_MODE_PROPERTY,
    LOGGER,
    OBJECT_SCAN_INTERVAL,
    READ_PORTS,
    REMOTE_NON_COMMANDS,
    SUPPORTED_TYPES,
    TYPE_DIMMER,
    TYPE_HVAC,
    TYPE_MACRO,
    TYPE_PSU,
    TYPE_REMOTE,
)

type CortexConfigEntry = ConfigEntry[CortexCoordinator]


@dataclass(frozen=True, slots=True)
class SpurReading:
    """One power supply feed, from the IntelligentPowerSupply "Spur" property."""

    current: float | None  # mA
    relay_requested: bool | None
    current_fault: bool | None
    bus_fault: bool | None


def parse_spurs(raw: Any) -> dict[int, SpurReading]:
    """Parse the Spur list, whose values are text such as " 137ma" and "0"."""

    def flag(value: Any) -> bool | None:
        return {"0": False, "1": True}.get(str(value).strip())

    spurs: dict[int, SpurReading] = {}
    for item in [raw] if isinstance(raw, dict) else raw or []:
        if not isinstance(item, dict):
            continue
        try:
            number = int(item["SpurNumber"])
        except (KeyError, TypeError, ValueError):
            continue
        current = re.fullmatch(
            r"\s*(\d+(?:[.,]\d+)?)\s*ma\s*", str(item.get("Current")), re.IGNORECASE
        )
        spurs[number] = SpurReading(
            current=float(current[1].replace(",", ".")) if current else None,
            relay_requested=flag(item.get("RequestedRelayState")),
            current_fault=flag(item.get("CurrentFault")),
            bus_fault=flag(item.get("BusFault")),
        )
    return spurs


def parse_flag(raw: Any) -> bool | None:
    """Parse a Cortex on/off property ("1", "0", "-1", "true", "false")."""
    return {"1": True, "-1": True, "true": True, "0": False, "false": False}.get(
        str(raw).strip().lower()
    )


def parse_remote_commands(obj: CortexObject | None) -> dict[int, str]:
    """Return a remote's learned commands as {port number: description}."""
    raw = obj.attributes.get("Port") if obj else None
    commands: dict[int, str] = {}
    for item in [raw] if isinstance(raw, dict) else raw or []:
        if not isinstance(item, dict) or item.get("Type") != "In":
            continue
        name = str(item.get("Description") or "").strip()
        try:
            number = int(item["PortNumber"])
        except (KeyError, TypeError, ValueError):
            continue
        if name and name not in REMOTE_NON_COMMANDS:
            commands[number] = name
    return dict(sorted(commands.items()))


@dataclass(slots=True)
class CortexObjectState:
    """Latest readings for one Cortex object."""

    ports: dict[int, PortReading] = field(default_factory=dict)
    hvac_mode: int | None = None  # HVACMode property: 0 off, 1 heat, 2 cool, 3 auto
    paint_string: str | None = None  # fallback mode source, e.g. "H 22.00"
    spurs: dict[int, SpurReading] = field(default_factory=dict)  # power supply only
    macro_enabled: bool | None = None  # macros only
    commands: dict[int, str] = field(default_factory=dict)  # remotes only

    def __eq__(self, other: object) -> bool:
        """Compare by content so always_update=False can suppress no-op updates."""
        return (
            isinstance(other, CortexObjectState)
            and self.ports == other.ports
            and self.hvac_mode == other.hvac_mode
            and self.paint_string == other.paint_string
            and self.spurs == other.spurs
            and self.macro_enabled == other.macro_enabled
            and self.commands == other.commands
        )


class CortexCoordinator(DataUpdateCoordinator[dict[str, CortexObjectState]]):
    """Poll Cortex objects and expose them to the entity platforms."""

    config_entry: CortexConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: CortexConfigEntry,
        client: CortexClient,
        scan_interval: int,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
            always_update=False,
        )
        self.client = client
        self.objects: dict[str, CortexObject] = {}
        self._confirm_tasks: dict[str, asyncio.Task[None]] = {}
        self._next_scan = 0.0
        self._unreadable: set[str] = set()

    async def _async_setup(self) -> None:
        """Load the object list; runs before the first refresh."""
        try:
            all_objects = await self.client.get_objects()
        except CortexAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except CortexError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
            ) from err
        self.objects = {
            oid: obj for oid, obj in all_objects.items() if obj.type in SUPPORTED_TYPES
        }
        self._next_scan = self.hass.loop.time() + OBJECT_SCAN_INTERVAL
        LOGGER.debug(
            "Cortex exposes %d objects, %d supported", len(all_objects), len(self.objects)
        )

    async def async_scan_objects(self) -> None:
        """Re-read the object list to pick up added, renamed or removed objects.

        A new object is only added once its ports can be read, so a half
        configured object in Cortex cannot break updates for everything else.
        """
        self._next_scan = self.hass.loop.time() + OBJECT_SCAN_INTERVAL
        found = {
            oid: obj
            for oid, obj in (await self.client.get_objects()).items()
            if obj.type in SUPPORTED_TYPES
        }
        if not found:
            return  # an empty reply is more likely a fault than a deleted house
        for oid in [oid for oid in found if oid not in self.objects]:
            try:
                await self._read_object(found[oid])
            except CortexError as err:
                if oid not in self._unreadable:
                    self._unreadable.add(oid)
                    LOGGER.warning(
                        "New Cortex object %s (%s) cannot be read yet; check its "
                        "Web API access: %s",
                        found[oid].name,
                        oid,
                        err,
                    )
                del found[oid]
            else:
                self._unreadable.discard(oid)
        self.objects = found

    async def _async_update_data(self) -> dict[str, CortexObjectState]:
        """Fetch the ports we care about for every supported object."""
        if self.hass.loop.time() >= self._next_scan:
            try:
                await self.async_scan_objects()
            except CortexAuthError as err:
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="invalid_auth"
                ) from err
            except CortexError as err:
                LOGGER.debug("Object scan failed, keeping the current list: %s", err)
        try:
            async with asyncio.TaskGroup() as group:
                tasks = {
                    oid: group.create_task(self._read_object(obj))
                    for oid, obj in self.objects.items()
                }
        except* CortexAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except* CortexConnectionError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err
        except* CortexError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err.exceptions[0])},
            ) from err
        return {oid: task.result() for oid, task in tasks.items()}

    async def _read_object(self, obj: CortexObject) -> CortexObjectState:
        ports = READ_PORTS[obj.type]
        readings = await asyncio.gather(
            *(self.client.read_port(obj.object_id, port) for port in ports)
        )
        state = CortexObjectState(ports=dict(zip(ports, readings, strict=True)))
        if obj.type == TYPE_PSU:
            props = await self.client.get_properties(obj.object_id)
            state.spurs = parse_spurs(props.get("Spur"))
        if obj.type == TYPE_MACRO:
            props = await self.client.get_properties(obj.object_id)
            state.macro_enabled = parse_flag(props.get("MacroEnabled"))
        if obj.type == TYPE_REMOTE:
            state.commands = parse_remote_commands(
                await self.client.get_object(obj.object_id)
            )
        if obj.type == TYPE_HVAC:
            props = await self.client.get_properties(obj.object_id)
            try:
                state.hvac_mode = int(props[HVAC_MODE_PROPERTY])
            except (KeyError, TypeError, ValueError):
                # Older firmware: infer from the object's PaintString instead.
                fresh = await self.client.get_object(obj.object_id)
                if fresh is not None:
                    paint = fresh.attributes.get("PaintString")
                    state.paint_string = str(paint) if paint is not None else None
        return state

    async def async_refresh_object(self, object_id: str) -> None:
        """Re-read a single object (used by webhook pushes) and notify listeners."""
        obj = self.objects.get(object_id)
        if obj is None:
            return
        try:
            fresh = await self._read_object(obj)
        except CortexError as err:
            LOGGER.debug("Push refresh of %s failed (%s); full refresh", object_id, err)
            await self.async_request_refresh()
            return
        self._publish(object_id, fresh)

    async def async_confirm_command(self, object_id: str) -> None:
        """Show a command's result, then check again once Cortex logic has run."""
        await asyncio.sleep(COMMAND_SETTLE)
        await self.async_refresh_object(object_id)
        self.schedule_refresh(object_id)

    @callback
    def schedule_full_refresh(self) -> None:
        """Re-read everything shortly, after a macro that can change anything."""
        self.config_entry.async_create_background_task(
            self.hass, self._refresh_later(), f"{DOMAIN}_after_macro"
        )

    async def _refresh_later(self) -> None:
        await asyncio.sleep(CONFIRM_DELAY)
        await self.async_request_refresh()

    @callback
    def _publish(self, object_id: str, state: CortexObjectState) -> None:
        """Update one object without postponing the next full poll.

        async_set_updated_data would restart the poll timer, so frequent commands
        or pushes could stop every other object from being read.
        """
        self.data = {**(self.data or {}), object_id: state}
        self.async_update_listeners()


    async def async_apply_push(self, object_id: str, port: int, raw_value: str) -> bool:
        """Apply a value carried by a Cortex callback, then confirm with one read.

        Returns False when the push cannot be applied (unknown object or port, or
        an unparseable value); the caller should fall back to a refresh.
        """
        if (updated := self._merge(object_id, port, raw_value)) is None:
            return False
        self._publish(object_id, updated)
        self.schedule_refresh(object_id)
        return True

    @callback
    def async_apply_values(self, values: dict[tuple[str, int], str]) -> None:
        """Apply a callback carrying many tagged values.

        Cortex sends every listed value each time any one of them changes, so
        only objects that actually differ are updated and confirmed with a read.
        """
        changed: set[str] = set()
        for (object_id, port), raw_value in values.items():
            updated = self._merge(object_id, port, raw_value)
            if updated is None:
                LOGGER.debug(
                    "Cortex push value ignored: %s port %s = %r", object_id, port, raw_value
                )
                # A broken tag (renamed object, say): read the object instead.
                if object_id in self.objects:
                    self.schedule_refresh(object_id)
                continue
            if self._differs(object_id, port, updated):
                self._publish(object_id, updated)
                changed.add(object_id)
        for object_id in changed:
            self.schedule_refresh(object_id)

    def _merge(self, object_id: str, port: int, raw_value: str) -> CortexObjectState | None:
        """Return the object's state with one pushed value applied, or None."""
        obj = self.objects.get(object_id)
        if obj is None or not self.data or object_id not in self.data:
            return None
        # A power supply is only read: its Mains Power Loss port reports Value 100
        # while its State is false, so a pushed number cannot be trusted.
        if obj.type == TYPE_PSU or port not in READ_PORTS[obj.type]:
            return None
        value = parse_cortex_number(raw_value)
        if value is None:
            return None
        current = self.data[object_id]
        previous = current.ports.get(port)
        # Binary ports report 0 or 100 (Cortex help); a port with a State is binary.
        state = value > 0 if previous is not None and previous.state is not None else None
        ports = {**current.ports, port: PortReading(value, state)}
        if obj.type == TYPE_DIMMER and port == DIMMER_PORTS.level:
            # The level is 0 when off, so one pushed value gives both.
            ports[DIMMER_PORTS.state] = PortReading(100.0 if value > 0 else 0.0, value > 0)
        return replace(current, ports=ports)

    def _differs(self, object_id: str, port: int, updated: CortexObjectState) -> bool:
        """Whether a pushed value changes anything Home Assistant shows."""
        before = self.data[object_id].ports.get(port)
        after = updated.ports[port]
        if before is None:
            return True
        kind = self.objects[object_id].type
        numeric = (kind, port) in DECIMAL_PUSH_PORTS or (
            kind == TYPE_DIMMER and port == DIMMER_PORTS.level
        )
        if numeric:
            return abs(before.value - after.value) >= 0.05
        return bool(before.state) != (after.value > 0)

    def schedule_refresh(self, object_id: str) -> None:
        """Re-read one object shortly, giving Cortex logic time to run."""
        if (pending := self._confirm_tasks.pop(object_id, None)) is not None:
            pending.cancel()
        self._confirm_tasks[object_id] = self.config_entry.async_create_background_task(
            self.hass,
            self._confirm(object_id),
            f"{DOMAIN}_confirm_{object_id}",
        )

    async def _confirm(self, object_id: str) -> None:
        await asyncio.sleep(CONFIRM_DELAY)
        await self.async_refresh_object(object_id)


def parse_cortex_number(raw: str) -> float | None:
    """Parse text substituted by a Cortex tag, for example "0.00", "100" or "1,5"."""
    text = str(raw).strip().replace(",", ".")
    lowered = text.lower()
    if lowered in ("true", "on"):
        return 100.0
    if lowered in ("false", "off"):
        return 0.0
    try:
        return float(text)
    except ValueError:
        return None
