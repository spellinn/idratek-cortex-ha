"""Receive Cortex Web API Client callbacks (webhook push)."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .api import CortexObject
from .const import (
    DECIMAL_PUSH_PORTS,
    DIMMER_PORTS,
    DOMAIN,
    LOGGER,
    PUSH_PORTS,
    TYPE_ANALOGUE,
    TYPE_BOILER,
    TYPE_DIMMER,
    TYPE_DOOR,
    TYPE_HEATZONE,
    TYPE_HOMEEASY_LIGHT,
    TYPE_HUMIDITY,
    TYPE_LIGHT,
    TYPE_LIGHTLEVEL,
    TYPE_MOTION,
    TYPE_ONOFFLOAD,
    TYPE_ROOM,
    TYPE_TEMPERATURE,
)
from .coordinator import CortexConfigEntry, CortexCoordinator

ID_KEYS = ("id", "idnumber", "object", "objectid")
PORT_KEYS = ("port", "portnumber")
VALUE_KEYS = ("value",)
# Multi-value pushes use one key per value: <IDNumber>_<port>, for example 172_13.
PAIR_KEY = re.compile(r"(\d+)[_.](\d+)")
# A key can also be the object's name, or "name.port description" for another
# port. These characters would not survive in a hand-typed URL key.
UNSAFE_KEY_CHARS = frozenset("&=#+%?<>")
MAX_REPORTED_KEYS = 100

ROOM_DELAYED_PORT = 8
# Order and headings of the generated setup list.
LIST_SECTIONS: tuple[tuple[str, frozenset[str]], ...] = (
    ("Motion sensors", frozenset({TYPE_MOTION})),
    (
        "Lights and switches",
        frozenset({TYPE_DIMMER, TYPE_LIGHT, TYPE_HOMEEASY_LIGHT, TYPE_ONOFFLOAD}),
    ),
    ("Doors", frozenset({TYPE_DOOR})),
    ("Room occupancy", frozenset({TYPE_ROOM})),
    ("Heating", frozenset({TYPE_HEATZONE, TYPE_BOILER})),
    (
        "Sensors (optional, they change slowly)",
        frozenset(
            {TYPE_TEMPERATURE, TYPE_HUMIDITY, TYPE_LIGHTLEVEL, TYPE_ANALOGUE}
        ),
    ),
)
DELAYED_HEADING = "Room delayed occupancy (optional)"


@dataclass(frozen=True, slots=True)
class PushRow:
    """One value Cortex can send: an object's output port."""

    obj: CortexObject
    port: int
    label: str  # the Cortex port description used in the tag


def main_port(object_type: str) -> int:
    """The port meant when a key is just the object's name."""
    # A dimmer's level also says whether it is on, so it is the one to send.
    if object_type == TYPE_DIMMER:
        return DIMMER_PORTS.level
    return PUSH_PORTS[object_type][0][0]


def normalise_key(text: str) -> str:
    """Compare names ignoring case, with underscores and spaces alike."""
    return " ".join(text.replace("_", " ").split()).casefold()


def name_aliases(coordinator: CortexCoordinator) -> dict[str, tuple[str, int] | None]:
    """Map every name-based key to (object ID, port); None means ambiguous."""
    aliases: dict[str, tuple[str, int] | None] = {}
    for obj in coordinator.objects.values():
        for port, label in PUSH_PORTS.get(obj.type, ()):
            names = [f"{obj.name}.{label}"]
            if port == main_port(obj.type):
                names.append(obj.name)
            target = (obj.object_id, port)
            for name in names:
                alias = normalise_key(name)
                aliases[alias] = target if aliases.get(alias, target) == target else None
    return aliases


def suggested_key(row: PushRow, aliases: dict[str, tuple[str, int] | None]) -> str:
    """A name-based key for the row, or the number form if the name is unusable."""
    name = row.obj.name
    if row.port != main_port(row.obj.type):
        name = f"{name}.{row.label}"
    key = "_".join(name.split())
    if (
        key.isascii()
        and not UNSAFE_KEY_CHARS.intersection(key)
        and not PAIR_KEY.fullmatch(key)
        and key.lower() not in (*ID_KEYS, *PORT_KEYS, *VALUE_KEYS)
        and aliases.get(normalise_key(key)) == (row.obj.object_id, row.port)
    ):
        return key
    return f"{row.obj.object_id}_{row.port}"


def webhook_id_for(entry_id: str) -> str:
    """Webhook ID for a config entry."""
    return f"{DOMAIN}_{entry_id}"


def webhook_urls(hass: HomeAssistant, entry_id: str) -> list[tuple[str, str]]:
    """Return (label, full URL) pairs that Cortex could use, most useful first.

    Cortex is a Windows application and may not resolve '.local' mDNS names, so
    an IP based URL is always offered as well.
    """
    hook = webhook_id_for(entry_id)
    path = webhook.async_generate_path(hook)
    candidates: list[tuple[str, dict[str, Any]]] = [
        ("Address you are using now", {"require_current_request": True}),
        (
            "Internal URL (Settings, System, Network)",
            {"allow_external": False, "allow_cloud": False, "allow_ip": False},
        ),
        (
            "IP address",
            {"allow_external": False, "allow_cloud": False, "allow_ip": True,
             "prefer_external": False},
        ),
    ]
    urls: list[tuple[str, str]] = []
    seen: set[str] = set()
    for label, kwargs in candidates:
        try:
            base = get_url(hass, **kwargs)
        except NoURLAvailableError:
            continue
        if base not in seen:
            seen.add(base)
            urls.append((label, f"{base}{path}"))
    if not urls:
        urls.append(("Path only", path))
    return urls


def push_cheatsheet(coordinator: CortexCoordinator) -> str:
    """Markdown list of the key/value rows for the Cortex Web API Client entry."""
    aliases = name_aliases(coordinator)
    sections: dict[str, list[str]] = {title: [] for title, _ in LIST_SECTIONS}
    sections[DELAYED_HEADING] = []
    for obj in sorted(coordinator.objects.values(), key=lambda o: o.name.lower()):
        for port, label in PUSH_PORTS.get(obj.type, ()):
            if obj.type == TYPE_DIMMER and port != main_port(obj.type):
                continue
            if obj.type == TYPE_ROOM and port == ROOM_DELAYED_PORT:
                title = DELAYED_HEADING
            else:
                title = next(name for name, types in LIST_SECTIONS if obj.type in types)
            fmt = "?" if (obj.type, port) in DECIMAL_PUSH_PORTS else "?0"
            key = suggested_key(PushRow(obj, port, label), aliases)
            sections[title].append(f"- key `{key}` value `<{obj.name}.{label}={fmt}>`")
    text = "\n\n".join(
        f"**{title}**\n\n" + "\n".join(rows) for title, rows in sections.items() if rows
    )
    return text or "No pushable objects found."


def push_setup_message(hass: HomeAssistant, coordinator: CortexCoordinator) -> str:
    """Everything needed to fill in the Cortex entry for this installation."""
    urls = webhook_urls(hass, coordinator.config_entry.entry_id)
    url_list = "\n".join(f"- {label}: `{url}`" for label, url in urls)
    return (
        "In a Cortex Web API Client, add one entry with HTTP method `GET` and one of "
        f"these URLs:\n\n{url_list}\n\n"
        "Add a URL Key List row for each value you want. Then connect the output "
        "named in the value to the entry's `Send` port.\n\n"
        f"{push_cheatsheet(coordinator)}"
    )


def _flatten(data: Any, into: dict[str, str]) -> None:
    """Collect scalar values by lower-case key from any nesting; first one wins."""
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, dict | list):
                _flatten(value, into)
            elif value is not None:
                into.setdefault(str(key).lower(), str(value))
    elif isinstance(data, list):
        for item in data:
            _flatten(item, into)


async def _params(request: web.Request) -> dict[str, str]:
    """Query parameters first, then a JSON or form body."""
    params: dict[str, str] = {}
    _flatten(dict(request.query), params)
    if request.can_read_body:
        try:
            _flatten(await request.json(), params)
        except ValueError:
            try:
                _flatten(dict(await request.post()), params)
            except ValueError:
                pass
    return params


def _first(params: dict[str, str], keys: tuple[str, ...]) -> str | None:
    return next((params[key] for key in keys if key in params), None)


def async_register_push(hass: HomeAssistant, entry: CortexConfigEntry) -> None:
    """Register the webhook; unregister automatically on unload."""
    coordinator = entry.runtime_data
    reported: set[str] = set()

    def _named_values(params: dict[str, str]) -> dict[tuple[str, int], str]:
        """Values whose key is an object name rather than numbers."""
        aliases = name_aliases(coordinator)
        values: dict[tuple[str, int], str] = {}
        for key, value in params.items():
            if PAIR_KEY.fullmatch(key) or key in (*PORT_KEYS, *VALUE_KEYS):
                continue
            if target := aliases.get(normalise_key(key)):
                values[target] = value
            elif key not in reported and len(reported) < MAX_REPORTED_KEYS:
                reported.add(key)
                LOGGER.warning(
                    "Cortex push key '%s' %s; use a key from the push setup list",
                    key,
                    "matches more than one object"
                    if normalise_key(key) in aliases
                    else "does not match any object",
                )
        return values

    async def _handle(
        hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> web.Response:
        params = await _params(request)
        values = {
            (match[1], int(match[2])): value
            for key, value in params.items()
            if (match := PAIR_KEY.fullmatch(key))
        }
        # Requests with an id use the older single-object forms.
        if _first(params, ID_KEYS) is None:
            values |= _named_values(params)
        if values:
            coordinator.async_apply_values(values)
            return web.Response(status=200)

        object_id = _first(params, ID_KEYS)
        if object_id is None or object_id not in coordinator.objects:
            LOGGER.debug("Cortex push without a known object id (%s); full refresh", object_id)
            await coordinator.async_request_refresh()
            return web.Response(status=200)

        port_text, value = _first(params, PORT_KEYS), _first(params, VALUE_KEYS)
        if port_text is not None and value is not None and port_text.strip().isdigit():
            if await coordinator.async_apply_push(object_id, int(port_text), value):
                LOGGER.debug("Cortex push applied: %s port %s = %s", object_id, port_text, value)
                return web.Response(status=200)
            LOGGER.debug(
                "Cortex push for %s port %s value %r not applicable; refreshing",
                object_id,
                port_text,
                value,
            )
        await coordinator.async_refresh_object(object_id)
        return web.Response(status=200)

    hook = webhook_id_for(entry.entry_id)
    webhook.async_register(
        hass,
        DOMAIN,
        "Idratek Cortex",
        hook,
        _handle,
        local_only=True,
        allowed_methods=["GET", "POST", "PUT"],
    )
    entry.async_on_unload(lambda: webhook.async_unregister(hass, hook))
