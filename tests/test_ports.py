"""Check every port mapping against port lists captured from a Cortex controller."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.idratek_cortex.button import ROOM_BUTTONS
from custom_components.idratek_cortex.const import (
    LIGHT_TYPES,
    PUSH_PORTS,
    READ_PORTS,
    SWITCH_TYPES,
)

LAYOUTS = json.loads((Path(__file__).parent / "fixtures" / "port_layouts.json").read_text())


@pytest.mark.parametrize("object_type", {**LIGHT_TYPES, **SWITCH_TYPES})
def test_command_ports(object_type: str) -> None:
    """Command ports exist under the description used to trigger them."""
    ports = {**LIGHT_TYPES, **SWITCH_TYPES}[object_type]
    layout = LAYOUTS[object_type]
    assert layout[str(ports.on)] == [ports.on_desc, "In"]
    assert layout[str(ports.off)] == [ports.off_desc, "In"]
    assert layout[str(ports.state)][1] == "Out"
    if ports.level is not None:
        assert layout[str(ports.level)][1] == "ValueOut"
        assert layout[str(ports.set_level)] == [ports.set_level_desc, "ValueIn"]


@pytest.mark.parametrize("object_type", READ_PORTS)
def test_read_ports_are_outputs(object_type: str) -> None:
    """State is never read from a command input (HVAC room temperature excepted)."""
    for port in READ_PORTS[object_type]:
        kind = LAYOUTS[object_type][str(port)][1]
        assert kind in ("Out", "ValueOut") or (object_type, port) == ("HVAC", 0)


@pytest.mark.parametrize("object_type", PUSH_PORTS)
def test_push_ports(object_type: str) -> None:
    """Callback ports carry the description Cortex shows."""
    for port, description in PUSH_PORTS[object_type]:
        assert LAYOUTS[object_type][str(port)][0] == description


def test_room_buttons() -> None:
    """Room buttons pulse the named input."""
    for button in ROOM_BUTTONS:
        assert LAYOUTS["Room"][str(button.port)] == [button.port_description, "In"]
