"""Fixtures for Idratek Cortex tests."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import DEFAULT, AsyncMock, patch

import pytest

from custom_components.idratek_cortex.api import CortexObject, PortReading
from custom_components.idratek_cortex.const import DOMAIN
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from pytest_homeassistant_custom_component.common import MockConfigEntry

OBJECTS = {
    "18": CortexObject("18", "45HVC", "House", "World", {}),
    "178": CortexObject("178", "Lounge lights", "IdratekDimmer1", "Lounge", {}),
    "130": CortexObject("130", "Outside light", "Light", "Ground", {}),
    "257": CortexObject("257", "Extractor fan", "OnOffLoad", "Bathroom", {}),
    "42": CortexObject("42", "Front Bedroom Radiator", "HVAC", "Front bedroom", {}),
    "27": CortexObject("27", "Porch", "Room", "Ground", {}),
    "110": CortexObject("110", "Kitchen Motion", "Motion", "Kitchen", {}),
    "389": CortexObject("389", "Snug Temperature", "Temperature", "Snug", {}),
    "108": CortexObject("108", "Kitchen Humidity", "Humidity", "Kitchen", {}),
    "113": CortexObject("113", "Kitchen LightLevel", "LightLevel", "Kitchen", {}),
    "266": CortexObject("266", "Front bedroom Door", "Door", "Front bedroom", {}),
    "53": CortexObject("53", "Power Supply", "IntelligentPowerSupply", "45HVC", {}),
    "156": CortexObject("156", "Lounge radiator valves", "HeatZone", "Snug", {}),
    "122": CortexObject("122", "Boiler", "Boiler", "Lower ground", {}),
    "168": CortexObject("168", "DN1 Temperature", "AnalogueSignal", "Back bedroom", {}),
    "155": CortexObject("155", "Macro: Lower screen", "Macro", "Snug", {}),
    "404": CortexObject("404", "Amplifier", "RemoteControlHandset", "Snug", {}),
}
# Ports of a remote as GET /Objects.json/<id> returns them.
REMOTE_PORTS = [
    {"PortNumber": str(number), "Type": kind, "Description": name}
    for number, kind, name in (
        (3, "In", "On"),
        (8, "In", "Volume up"),
        (90, "ValueOut", "Icon off time"),
        (1000, "In", "Learn Handset"),
        (1001, "In", "Stop Learning"),
    )
]
SPURS = [
    {"SpurNumber": str(n), "Current": current, "RequestedRelayState": "1",
     "CurrentFault": "0", "BusFault": "0"}
    for n, current in enumerate((" 137ma", "  88ma", "  53ma", " 151ma"), start=1)
]
PORTS = {
    ("178", 15): PortReading(0.0, True),
    ("178", 13): PortReading(80.0, False),
    ("130", 15): PortReading(0.0, False),
    ("257", 16): PortReading(100.0, True),
    ("42", 0): PortReading(22.78, None),
    ("42", 17): PortReading(0.0, False),
    ("42", 18): PortReading(0.0, False),
    ("42", 46): PortReading(22.0, None),
    ("42", 47): PortReading(-1000.0, None),
    ("27", 2): PortReading(0.0, False),
    ("27", 8): PortReading(0.0, False),
    ("110", 0): PortReading(100.0, True),
    ("266", 2): PortReading(100.0, True),
    ("389", 0): PortReading(21.5390625, False),
    ("108", 0): PortReading(48.1, False),
    ("108", 5): PortReading(10.584, False),
    ("113", 0): PortReading(14.0, False),
    ("113", 1): PortReading(100.0, True),
    ("53", 0): PortReading(0.0, False),
    ("53", 1): PortReading(429.0, False),
    ("53", 11): PortReading(100.0, False),  # as seen live: Value 100, State false
    ("156", 2): PortReading(100.0, True),
    ("122", 2): PortReading(0.0, False),
    ("168", 2): PortReading(26.4159, False),
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading of custom integrations in tests."""


@pytest.fixture(autouse=True)
def fail_on_ha_usage_reports(caplog):
    """Fail a test if Home Assistant reports deprecated usage by the integration."""
    yield
    reports = [
        record.getMessage()
        for when in ("setup", "call")
        for record in caplog.get_records(when)
        if "Detected that custom integration 'idratek_cortex'" in record.getMessage()
    ]
    assert not reports, reports[0]


@pytest.fixture
def ports() -> dict:
    """Mutable copy of the fake Cortex port values."""
    return dict(PORTS)


@pytest.fixture
def mock_client(ports) -> Generator[AsyncMock]:
    """Patch the Cortex client used by the integration and the config flow."""
    with (
        patch("custom_components.idratek_cortex.CortexClient", autospec=True) as init_cls,
        patch("custom_components.idratek_cortex.config_flow.CortexClient", new=init_cls),
    ):
        client = init_cls.return_value
        client.get_objects.return_value = OBJECTS
        client.read_port.side_effect = lambda oid, port: ports[(oid, port)]
        client.get_properties.return_value = {"IDNumber": "42", "HVACMode": "1"}
        # The power supply has its own properties; others use return_value above.
        client.get_properties.side_effect = lambda oid: (
            {"IDNumber": "53", "Spur": [dict(s) for s in SPURS]}
            if oid == "53"
            else {"IDNumber": "155", "MacroEnabled": "1"}
            if oid == "155"
            else DEFAULT
        )
        client.get_object.return_value = CortexObject(
            "42", "Front Bedroom Radiator", "HVAC", None, {"PaintString": "H 22.00"}
        )
        client.get_object.side_effect = lambda oid: (
            CortexObject(
                "404", "Amplifier", "RemoteControlHandset", None,
                {"Port": [dict(p) for p in REMOTE_PORTS]},
            )
            if oid == "404"
            else DEFAULT
        )
        yield client


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """A configured entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Cortex: 45HVC",
        unique_id="house-18",
        data={
            CONF_HOST: "192.168.50.61",
            CONF_PORT: 80,
            CONF_USERNAME: "ha",
            CONF_PASSWORD: "secret",
        },
    )
