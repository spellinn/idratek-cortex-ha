"""Setup, entity state and command tests."""

from __future__ import annotations

import re
from unittest.mock import DEFAULT, patch

import pytest

from custom_components.idratek_cortex.api import (
    CortexApiError,
    CortexAuthError,
    CortexObject,
    PortReading,
)
from custom_components.idratek_cortex.const import DOMAIN
from custom_components.idratek_cortex.coordinator import parse_spurs
from custom_components.idratek_cortex.push import (
    name_aliases,
    normalise_key,
    push_cheatsheet,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import OBJECTS, REMOTE_PORTS, SPURS


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_entities_and_state(hass, mock_client, mock_config_entry) -> None:
    await _setup(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED

    dimmer = hass.states.get("light.lounge_lights")
    assert dimmer.state == "on"
    assert dimmer.attributes["brightness"] == 204  # 80% of 255
    assert hass.states.get("light.outside_light").state == "off"
    assert hass.states.get("switch.extractor_fan").state == "on"

    climate = hass.states.get("climate.front_bedroom_radiator")
    assert climate.state == "heat"
    assert climate.attributes["current_temperature"] == 22.8
    assert climate.attributes["temperature"] == 22.0
    assert climate.attributes["hvac_action"] == "idle"
    assert climate.attributes["hvac_modes"] == ["off", "heat"]

    assert hass.states.get("binary_sensor.porch").state == "off"
    assert hass.states.get("binary_sensor.porch").attributes["device_class"] == "occupancy"
    assert hass.states.get("binary_sensor.porch_occupied_delayed").state == "off"
    assert hass.states.get("binary_sensor.kitchen_motion").state == "on"
    door = hass.states.get("binary_sensor.front_bedroom_door")
    assert (door.state, door.attributes["device_class"]) == ("on", "door")

    temp = hass.states.get("sensor.snug_temperature")
    assert float(temp.state) == pytest.approx(21.5, abs=0.1)
    assert temp.attributes["unit_of_measurement"] == "°C"
    assert temp.attributes["device_class"] == "temperature"

    humidity = hass.states.get("sensor.kitchen_humidity")
    assert float(humidity.state) == pytest.approx(48.1, abs=0.05)
    assert (humidity.attributes["device_class"], humidity.attributes["unit_of_measurement"]) == (
        "humidity",
        "%",
    )
    assert float(hass.states.get("sensor.kitchen_humidity_dew_point").state) == pytest.approx(
        10.6, abs=0.05
    )
    level = hass.states.get("sensor.kitchen_lightlevel")
    assert float(level.state) == pytest.approx(14.0)
    assert "device_class" not in level.attributes
    assert hass.states.get("binary_sensor.kitchen_lightlevel_dark").state == "on"


async def test_light_commands(hass, mock_client, mock_config_entry) -> None:
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.lounge_lights", "brightness": 255}, blocking=True
    )
    mock_client.write_port_value.assert_awaited_with(
        "178", 10, 100, name="Lounge lights", description="Set Dimmer ON Value"
    )
    mock_client.trigger.assert_awaited_with("Lounge lights", "178", "Turn On", 5)
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.outside_light"}, blocking=True
    )
    mock_client.trigger.assert_awaited_with("Outside light", "130", "Turn On", 5)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.extractor_fan"}, blocking=True
    )
    mock_client.trigger.assert_awaited_with("Extractor fan", "257", "Turn off", 2)


async def test_back_to_back_commands_show_at_once(
    hass, mock_client, mock_config_entry, ports
) -> None:
    """A second command must not wait for the coordinator's 10 second debouncer."""
    await _setup(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    next_poll = coordinator._unsub_refresh
    reads = mock_client.read_port.await_count
    for level in (40.0, 70.0):
        ports[("178", 13)] = PortReading(level, False)
        await hass.services.async_call(
            "light", "turn_on", {"entity_id": "light.lounge_lights"}, blocking=True
        )
        brightness = hass.states.get("light.lounge_lights").attributes["brightness"]
        assert round(brightness / 2.55) == level
    assert mock_client.read_port.await_count == reads + 4  # only the dimmer's two ports
    assert coordinator._unsub_refresh is next_poll  # the full poll was not postponed


async def test_command_waits_for_cortex_to_apply_it(
    hass, mock_client, mock_config_entry, ports
) -> None:
    """Cortex replies to a command before its ports change."""
    await _setup(hass, mock_config_entry)

    async def _trigger(*args):
        off = PortReading(0.0, False)
        hass.loop.call_later(0.3, lambda: ports.update({("178", 15): off, ("178", 13): off}))

    mock_client.trigger.side_effect = _trigger
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": "light.lounge_lights"}, blocking=True
    )
    assert hass.states.get("light.lounge_lights").state == "off"


async def test_climate_commands(hass, mock_client, mock_config_entry) -> None:
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.front_bedroom_radiator", "temperature": 21.5},
        blocking=True,
    )
    mock_client.write_port_value.assert_awaited_with(
        "42",
        31,
        21.5,
        name="Front Bedroom Radiator",
        description="Heating temporary change Set-point value",
    )
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.front_bedroom_radiator", "hvac_mode": "off"},
        blocking=True,
    )
    mock_client.set_property.assert_awaited_with("42", "HVACMode", 0)


async def test_auth_failure_starts_reauth(hass, mock_client, mock_config_entry) -> None:
    mock_client.get_objects.side_effect = CortexAuthError("401")
    await _setup_expect_fail(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    assert any(mock_config_entry.async_get_active_flows(hass, {"reauth"}))


async def _setup_expect_fail(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_webhook_refreshes(hass, hass_client_no_auth, mock_client, mock_config_entry) -> None:
    await _setup(hass, mock_config_entry)
    calls = mock_client.read_port.await_count
    client = await hass_client_no_auth()
    hook = f"/api/webhook/idratek_cortex_{mock_config_entry.entry_id}"
    resp = await client.get(f"{hook}?id=130")
    assert resp.status == 200
    await hass.async_block_till_done()
    assert mock_client.read_port.await_count == calls + 1  # only object 130 re-read
    resp = await client.post(hook, json={"Cortex_HAAPI": {"IDNumber": "257"}})
    assert resp.status == 200
    await hass.async_block_till_done()
    assert mock_client.read_port.await_count == calls + 2
    resp = await client.post(hook, json={})  # no id: full refresh
    assert resp.status == 200


async def test_options_flow_shows_urls(hass, mock_client, mock_config_entry) -> None:
    await _setup(hass, mock_config_entry)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] == "form"
    assert "/api/webhook/idratek_cortex_" in result["description_placeholders"]["webhook_urls"]


async def test_value_push_applies_instantly_then_confirms(
    hass, hass_client_no_auth, mock_client, mock_config_entry, ports, monkeypatch
) -> None:
    monkeypatch.setattr("custom_components.idratek_cortex.coordinator.CONFIRM_DELAY", 30)
    await _setup(hass, mock_config_entry)
    hook = f"/api/webhook/idratek_cortex_{mock_config_entry.entry_id}"
    client = await hass_client_no_auth()
    reads = mock_client.read_port.await_count

    resp = await client.get(f"{hook}?id=27&port=2&value=100.00")
    assert resp.status == 200
    await hass.async_block_till_done(wait_background_tasks=False)
    assert hass.states.get("binary_sensor.porch").state == "on"
    assert mock_client.read_port.await_count == reads  # no network read yet

    resp = await client.post(hook, json={"id": "27", "port": "2", "value": "0.00"})
    assert resp.status == 200
    await hass.async_block_till_done(wait_background_tasks=False)
    assert hass.states.get("binary_sensor.porch").state == "off"


async def test_value_push_confirmation_read(
    hass, hass_client_no_auth, mock_client, mock_config_entry, ports, monkeypatch
) -> None:
    monkeypatch.setattr("custom_components.idratek_cortex.coordinator.CONFIRM_DELAY", 0)
    await _setup(hass, mock_config_entry)
    hook = f"/api/webhook/idratek_cortex_{mock_config_entry.entry_id}"
    client = await hass_client_no_auth()
    ports[("27", 2)] = type(ports[("27", 2)])(100.0, True)  # Cortex agrees
    await client.get(f"{hook}?id=27&port=2&value=100")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("binary_sensor.porch").state == "on"
    # Cortex disagrees on confirmation: Cortex wins.
    ports[("27", 2)] = type(ports[("27", 2)])(0.0, False)
    await client.get(f"{hook}?id=27&port=2&value=100")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("binary_sensor.porch").state == "off"


async def test_bad_push_values_fall_back_to_refresh(
    hass, hass_client_no_auth, mock_client, mock_config_entry
) -> None:
    await _setup(hass, mock_config_entry)
    hook = f"/api/webhook/idratek_cortex_{mock_config_entry.entry_id}"
    client = await hass_client_no_auth()
    reads = mock_client.read_port.await_count
    for query in ("id=27&port=2&value=abc", "id=27&port=99&value=100", "id=999&port=2&value=1"):
        resp = await client.get(f"{hook}?{query}")
        assert resp.status == 200
    await hass.async_block_till_done()
    assert mock_client.read_port.await_count > reads
    assert hass.states.get("binary_sensor.porch").state == "off"


async def test_options_cheatsheet_lists_objects(hass, mock_client, mock_config_entry) -> None:
    await _setup(hass, mock_config_entry)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    sheet = result["description_placeholders"]["push_objects"]
    assert "key `Porch` value `<Porch.Occupied state output=?0>`" in sheet
    assert "key `Lounge_lights` value `<Lounge lights.Set Level (Output)=?0>`" in sheet
    assert "Lounge lights.Set On" not in sheet  # a dimmer's level is enough


async def test_temperature_push_and_missing_source(
    hass, hass_client_no_auth, mock_client, mock_config_entry, ports, monkeypatch
) -> None:
    monkeypatch.setattr("custom_components.idratek_cortex.coordinator.CONFIRM_DELAY", 30)
    await _setup(hass, mock_config_entry)
    hook = f"/api/webhook/idratek_cortex_{mock_config_entry.entry_id}"
    client = await hass_client_no_auth()
    resp = await client.get(f"{hook}?id=389&port=0&value=19.75")
    assert resp.status == 200
    await hass.async_block_till_done(wait_background_tasks=False)
    assert float(hass.states.get("sensor.snug_temperature").state) == pytest.approx(19.75, abs=0.01)

    await client.get(f"{hook}?id=389&port=0&value=-1000.00")
    await hass.async_block_till_done(wait_background_tasks=False)
    assert hass.states.get("sensor.snug_temperature").state == "unknown"

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert "value `<Snug Temperature.Temperature Output=?>`" in result[
        "description_placeholders"
    ]["push_objects"]


async def test_light_level_push_and_cheatsheet(
    hass, hass_client_no_auth, mock_client, mock_config_entry, monkeypatch
) -> None:
    monkeypatch.setattr("custom_components.idratek_cortex.coordinator.CONFIRM_DELAY", 30)
    await _setup(hass, mock_config_entry)
    hook = f"/api/webhook/idratek_cortex_{mock_config_entry.entry_id}"
    client = await hass_client_no_auth()
    await client.get(f"{hook}?id=113&port=1&value=0")
    await client.get(f"{hook}?id=113&port=0&value=250.50")
    await hass.async_block_till_done(wait_background_tasks=False)
    assert hass.states.get("binary_sensor.kitchen_lightlevel_dark").state == "off"
    assert float(hass.states.get("sensor.kitchen_lightlevel").state) == pytest.approx(250.5)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    sheet = result["description_placeholders"]["push_objects"]
    assert "`<Kitchen Humidity.Humidity Output=?>`" in sheet
    assert "`<Kitchen LightLevel.Light Level Output=?>`" in sheet
    assert "`<Kitchen LightLevel.Dark Output=?0>`" in sheet


async def test_room_motion_button_pulses_port_and_rereads_room(
    hass, mock_client, mock_config_entry, ports, monkeypatch
) -> None:
    monkeypatch.setattr("custom_components.idratek_cortex.coordinator.CONFIRM_DELAY", 0)
    await _setup(hass, mock_config_entry)
    assert hass.states.get("button.porch_clear_occupied") is None  # disabled by default
    ports[("27", 2)] = type(ports[("27", 2)])(100.0, True)

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.porch_report_motion"}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    mock_client.trigger.assert_awaited_with(
        "Porch", "27", "Motion input and other PIR detectors", 0
    )
    assert hass.states.get("binary_sensor.porch").state == "on"


async def test_rescan_finds_new_renamed_and_removed_objects(
    hass, mock_client, mock_config_entry, ports
) -> None:
    await _setup(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    objects = dict(mock_client.get_objects.return_value)
    assert hass.states.get("binary_sensor.study") is None

    objects["500"] = CortexObject("500", "Study", "Room", "Ground", {})
    objects["130"] = CortexObject("130", "Garden light", "Light", "Ground", {})
    del objects["257"]
    mock_client.get_objects.return_value = objects
    ports[("500", 2)] = PortReading(100.0, True)
    ports[("500", 8)] = PortReading(100.0, True)

    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": _rescan_button(hass, mock_config_entry)},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert hass.states.get("binary_sensor.study").state == "on"
    assert hass.states.get("button.study_report_motion") is not None
    assert hass.states.get("switch.extractor_fan").state == "unavailable"
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.outside_light"}, blocking=True
    )
    mock_client.trigger.assert_awaited_with("Garden light", "130", "Turn On", 5)
    assert "500" in coordinator.objects


async def test_periodic_rescan_skips_unreadable_object(
    hass, mock_client, mock_config_entry, ports
) -> None:
    await _setup(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    objects = dict(mock_client.get_objects.return_value)
    objects["501"] = CortexObject("501", "Loft", "Room", "Ground", {})
    mock_client.get_objects.return_value = objects
    read = mock_client.read_port.side_effect

    async def _read(object_id, port):
        if object_id == "501":
            raise CortexApiError("not enabled")
        return read(object_id, port)

    mock_client.read_port.side_effect = _read
    coordinator._next_scan = 0  # the 5 minute timer has expired
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success
    assert hass.states.get("binary_sensor.loft") is None

    mock_client.read_port.side_effect = read
    ports[("501", 2)] = PortReading(0.0, False)
    ports[("501", 8)] = PortReading(0.0, False)
    coordinator._next_scan = 0
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.loft").state == "off"


async def test_one_push_carries_many_values(
    hass, hass_client_no_auth, mock_client, mock_config_entry, monkeypatch
) -> None:
    monkeypatch.setattr("custom_components.idratek_cortex.coordinator.CONFIRM_DELAY", 30)
    await _setup(hass, mock_config_entry)
    hook = f"/api/webhook/idratek_cortex_{mock_config_entry.entry_id}"
    client = await hass_client_no_auth()
    coordinator = mock_config_entry.runtime_data
    reads = mock_client.read_port.await_count

    resp = await client.get(f"{hook}?178_13=0&130_15=100&110_0=100&389_0=21.54&999_0=1")
    assert resp.status == 200
    await hass.async_block_till_done(wait_background_tasks=False)
    assert hass.states.get("light.lounge_lights").state == "off"  # level 0 means off
    assert hass.states.get("light.outside_light").state == "on"
    assert hass.states.get("binary_sensor.kitchen_motion").state == "on"
    assert mock_client.read_port.await_count == reads
    # Only what differed is confirmed; unchanged motion and temperature are not.
    assert set(coordinator._confirm_tasks) == {"178", "130"}

    await client.get(f"{hook}?178_13=60.00&130_15=0.00")
    await hass.async_block_till_done(wait_background_tasks=False)
    assert hass.states.get("light.lounge_lights").attributes["brightness"] == 153
    assert hass.states.get("light.outside_light").state == "off"


def _rescan_button(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        "button", DOMAIN, f"{entry.entry_id}_rescan_objects"
    )
    assert entity_id
    return entity_id


async def test_push_accepts_object_names(
    hass, hass_client_no_auth, mock_client, mock_config_entry, ports, caplog
) -> None:
    """Keys can be object names, with underscores or spaces, in any case."""
    await _setup(hass, mock_config_entry)
    http = await hass_client_no_auth()
    hook = f"/api/webhook/idratek_cortex_{mock_config_entry.entry_id}"

    ports[("178", 13)] = PortReading(40.0, False)
    ports[("110", 0)] = PortReading(0.0, False)
    ports[("27", 8)] = PortReading(100.0, True)
    await http.get(
        hook,
        params={
            "Lounge_lights": "40",
            "kitchen motion": "0",
            "Porch.Delayed_occupied_state_output": "100",
            "Lounge_lihgts": "1",
        },
    )
    await hass.async_block_till_done()

    assert hass.states.get("light.lounge_lights").attributes["brightness"] == 102
    assert hass.states.get("binary_sensor.kitchen_motion").state == "off"
    assert hass.states.get("binary_sensor.porch_occupied_delayed").state == "on"
    assert "'lounge_lihgts' does not match any object" in caplog.text


async def test_ambiguous_names_fall_back_to_numbers(
    hass, mock_client, mock_config_entry
) -> None:
    """Duplicate or URL-unsafe names are listed with number keys."""
    mock_client.get_objects.return_value = {
        **OBJECTS,
        "131": CortexObject("131", "outside_light", "Light", "Ground", {}),
        "132": CortexObject("132", "Bed & Bath", "Light", "Ground", {}),
    }
    mock_client.read_port.side_effect = lambda oid, port: PortReading(0.0, False)
    mock_client.get_properties.return_value = {"IDNumber": "42", "HVACMode": "0"}
    await _setup(hass, mock_config_entry)

    sheet = push_cheatsheet(mock_config_entry.runtime_data)

    assert "key `130_15` value `<Outside light.Set On (Output)=?0>`" in sheet
    assert "key `131_15`" in sheet
    assert "key `132_15` value `<Bed & Bath.Set On (Output)=?0>`" in sheet
    assert name_aliases(mock_config_entry.runtime_data)["outside light"] is None


async def test_every_listed_key_resolves_to_its_own_port(
    hass, mock_client, mock_config_entry
) -> None:
    """What the list tells the user to type is what the webhook understands."""
    await _setup(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    aliases = name_aliases(coordinator)
    by_name = {obj.name: oid for oid, obj in coordinator.objects.items()}

    rows = re.findall(r"key `([^`]+)` value `<([^.]+)\.", push_cheatsheet(coordinator))

    assert rows
    for key, name in rows:
        assert aliases[normalise_key(key)][0] == by_name[name]


async def test_push_list_button_creates_notification(
    hass, mock_client, mock_config_entry
) -> None:
    await _setup(hass, mock_config_entry)

    with patch(
        "custom_components.idratek_cortex.button.persistent_notification.async_create"
    ) as create:
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": "button.cortex_192_168_50_61_create_push_setup_list"},
            blocking=True,
        )

    message = create.call_args.args[1]
    assert f"/api/webhook/idratek_cortex_{mock_config_entry.entry_id}" in message
    assert "key `Lounge_lights` value `<Lounge lights.Set Level (Output)=?0>`" in message
    assert "key `Kitchen_Motion` value `<Kitchen Motion.Output=?0>`" in message
    assert create.call_args.kwargs["title"] == "Cortex push setup list"


def _dim(hass, action: str, entity_id: str = "light.lounge_lights", **data):
    return hass.services.async_call(
        DOMAIN, action, {"entity_id": entity_id, **data}, blocking=True
    )


@pytest.mark.parametrize(
    ("action", "level", "data", "expected"),
    [
        ("dim_up", 40.0, {}, 50),
        ("dim_down", 40.0, {}, 30),
        ("dim_up", 95.0, {}, 100),
        ("dim_down", 5.0, {}, 1),
        ("dim_up", 40.0, {"step": 25}, 65),
        ("dim_up", 100.0, {}, None),
        ("dim_down", 1.0, {}, None),
        ("dim_down", 0.0, {}, None),
    ],
)
async def test_dim_steps_from_the_level_in_cortex_now(
    hass, mock_client, mock_config_entry, ports, action, level, data, expected
) -> None:
    await _setup(hass, mock_config_entry)
    ports[("178", 13)] = PortReading(level, True)  # changed in Cortex, not yet polled

    await _dim(hass, action, **data)

    if expected is None:
        mock_client.write_port_value.assert_not_called()
    else:
        assert mock_client.write_port_value.call_args.args == ("178", 10, expected)
    mock_client.trigger.assert_not_called()


async def test_dim_when_off(hass, mock_client, mock_config_entry, ports) -> None:
    await _setup(hass, mock_config_entry)
    ports[("178", 15)] = PortReading(0.0, False)
    ports[("178", 13)] = PortReading(0.0, False)

    await _dim(hass, "dim_down")
    mock_client.write_port_value.assert_not_called()
    mock_client.trigger.assert_not_called()

    await _dim(hass, "dim_up")
    assert mock_client.write_port_value.call_args.args == ("178", 10, 10)
    mock_client.trigger.assert_called_once_with("Lounge lights", "178", "Turn On", 5)


async def test_dim_ignores_on_off_lights_and_reports_errors(
    hass, mock_client, mock_config_entry
) -> None:
    await _setup(hass, mock_config_entry)

    await _dim(hass, "dim_up", "light.outside_light")
    mock_client.write_port_value.assert_not_called()
    mock_client.trigger.assert_not_called()

    mock_client.write_port_value.side_effect = CortexApiError("refused")
    with pytest.raises(HomeAssistantError):
        await _dim(hass, "dim_up")


async def test_power_supply(
    hass, hass_client_no_auth, mock_client, mock_config_entry, ports
) -> None:
    await _setup(hass, mock_config_entry)
    state = hass.states.get

    total = state("sensor.power_supply_supply_current")
    assert total.state == "429.0"
    assert total.attributes["unit_of_measurement"] == "mA"
    assert state("sensor.power_supply_spur_1_current").state == "137.0"
    assert state("sensor.power_supply_spur_4_current").state == "151.0"
    assert state("binary_sensor.power_supply_mains_power_loss").state == "off"
    assert state("binary_sensor.power_supply_tamper").state == "off"
    fault = state("binary_sensor.power_supply_spur_2_fault")
    assert fault.state == "off"
    assert fault.attributes["relay_requested"] is True

    # A pushed number must not turn the mains sensor on: Value is 100 when normal.
    client = await hass_client_no_auth()
    await client.get(f"/api/webhook/{DOMAIN}_{mock_config_entry.entry_id}?53_11=100")
    await hass.async_block_till_done()
    assert state("binary_sensor.power_supply_mains_power_loss").state == "off"


def test_parse_spurs() -> None:
    spurs = parse_spurs(
        [
            {"SpurNumber": "1", "Current": "1200ma", "CurrentFault": "1", "BusFault": "0"},
            {"SpurNumber": "2", "Current": "?", "CurrentFault": "x"},
            {"Current": "1ma"},
        ]
    )
    assert list(spurs) == [1, 2]
    assert spurs[1].current == 1200 and spurs[1].current_fault is True
    assert spurs[2].current is None and spurs[2].current_fault is None
    assert parse_spurs(None) == {}


async def test_spur_switch(hass, mock_client, mock_config_entry, ports) -> None:
    await _setup(hass, mock_config_entry)
    entity = "switch.power_supply_spur_2_power"
    assert hass.states.get(entity).state == "on"
    entry = er.async_get(hass).async_get(entity)
    assert entry.entity_category is EntityCategory.CONFIG

    spurs = [dict(spur) for spur in SPURS]
    mock_client.get_properties.side_effect = lambda oid: (
        {"IDNumber": "53", "Spur": spurs} if oid == "53" else DEFAULT
    )

    async def accept(object_id, name, value) -> None:
        spurs[int(name[-1]) - 1]["RequestedRelayState"] = str(value)

    async def turn(service: str) -> None:
        await hass.services.async_call(
            "switch", service, {"entity_id": entity}, blocking=True
        )

    mock_client.set_property.side_effect = accept
    await turn("turn_off")
    mock_client.set_property.assert_awaited_once_with("53", "RelayState2", 0)
    assert hass.states.get(entity).state == "off"
    assert hass.states.get("switch.power_supply_spur_1_power").state == "on"
    await turn("turn_on")
    assert hass.states.get(entity).state == "on"

    # As seen live: the write is applied but the reply is not JSON.
    async def applied_bad_reply(object_id, name, value) -> None:
        await accept(object_id, name, value)
        raise CortexApiError("Invalid JSON")

    mock_client.set_property.reset_mock()
    mock_client.set_property.side_effect = applied_bad_reply
    await turn("turn_off")
    assert hass.states.get(entity).state == "off"
    mock_client.set_property.assert_awaited_once()
    await turn("turn_on")
    assert hass.states.get(entity).state == "on"

    # Falls back to the object name if Cortex rejects the ID.
    calls = []

    async def name_only(object_id, name, value) -> None:
        calls.append(object_id)
        if object_id == "53":
            raise CortexApiError("405")
        await accept(object_id, name, value)

    mock_client.set_property.side_effect = name_only
    await turn("turn_off")
    assert calls == ["53", "Power Supply"]

    # A write that changes nothing is reported, whether or not the reply was bad.
    for failure in (None, CortexApiError("420")):
        mock_client.set_property.side_effect = failure
        with pytest.raises(HomeAssistantError):
            await turn("turn_on")
        assert hass.states.get(entity).state == "off"


async def test_heating_and_analogue_sensors(hass, mock_client, mock_config_entry) -> None:
    await _setup(hass, mock_config_entry)
    valve = hass.states.get("binary_sensor.lounge_radiator_valves")
    assert (valve.state, valve.attributes["device_class"]) == ("on", "opening")
    boiler = hass.states.get("binary_sensor.boiler")
    assert (boiler.state, boiler.attributes["device_class"]) == ("off", "running")
    temp = hass.states.get("sensor.dn1_temperature")
    assert float(temp.state) == pytest.approx(26.4, abs=0.1)
    assert temp.attributes["unit_of_measurement"] == "°C"


async def test_macro_button_starts_once(
    hass, mock_client, mock_config_entry, monkeypatch
) -> None:
    monkeypatch.setattr("custom_components.idratek_cortex.coordinator.CONFIRM_DELAY", 0)
    await _setup(hass, mock_config_entry)
    mock_client.press.assert_not_awaited()  # setup never runs anything

    async def press() -> None:
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.macro_lower_screen"}, blocking=True
        )

    await press()
    await hass.async_block_till_done(wait_background_tasks=True)
    mock_client.press.assert_awaited_once_with("155", 0)
    mock_client.trigger.assert_not_awaited()

    mock_client.press.side_effect = CortexApiError("404")
    with pytest.raises(HomeAssistantError):
        await press()
    assert mock_client.press.await_count == 2  # no retry


async def test_macro_enable_switch(
    hass, mock_client, mock_config_entry, monkeypatch
) -> None:
    monkeypatch.setattr("custom_components.idratek_cortex.coordinator.CONFIRM_DELAY", 0)
    monkeypatch.setattr("custom_components.idratek_cortex.coordinator.COMMAND_SETTLE", 0)
    await _setup(hass, mock_config_entry)
    entity = "switch.macro_lower_screen_enabled"
    assert hass.states.get(entity) is None  # disabled by default
    er.async_get(hass).async_update_entity(entity, disabled_by=None)
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "on"

    for service, port in (("turn_off", 9), ("turn_on", 8)):
        await hass.services.async_call(
            "switch", service, {"entity_id": entity}, blocking=True
        )
        mock_client.press.assert_awaited_with("155", port)


async def test_remote_commands(hass, mock_client, mock_config_entry) -> None:
    await _setup(hass, mock_config_entry)
    names = [s.entity_id for s in hass.states.async_all("button") if "amplifier" in s.entity_id]
    assert sorted(names) == ["button.amplifier_on", "button.amplifier_volume_up"]
    mock_client.press.assert_not_awaited()

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.amplifier_volume_up"}, blocking=True
    )
    mock_client.press.assert_awaited_once_with("404", 8)

    # A newly learned command appears, and a removed one goes unavailable.
    ports = [p for p in REMOTE_PORTS if p["PortNumber"] != "3"]
    ports.append({"PortNumber": "9", "Type": "In", "Description": "Volume down"})
    mock_client.get_object.side_effect = lambda oid: CortexObject(
        oid, "Amplifier", "RemoteControlHandset", None, {"Port": ports}
    )
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("button.amplifier_volume_down") is not None
    assert hass.states.get("button.amplifier_on").state == "unavailable"
