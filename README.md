# Idratek Cortex for Home Assistant

A native Home Assistant custom integration (domain `idratek_cortex`) for the Idratek Cortex Web API. It replaces the earlier external REST bridge container. Everything runs inside Home Assistant, so there is no separate service, no Key Vault and no pushed pseudo-states: entities are real registry entities with unique IDs, devices and areas.

Built against the Home Assistant developer documentation (Building integrations, published 16 October 2026) and tested on Home Assistant 2026.10.2.

## Supported objects

| Cortex type | Home Assistant | State port | On / Off input ports | Notes |
|---|---|---|---|---|
| IdratekDimmer1 | light (brightness) | 15 | 5 / 6 | Level read from port 13 (0-100); brightness sets the dimmer's On Level (port 10), then turns it on |
| Light, HomeEasyLight | light (on/off) | 15 | 5 / 6 | Port 98 (RF association) is ignored |
| OnOffLoad | switch (outlet) | 16 | 1 / 2 | Port 17 is inverted and not used |
| Room | binary_sensor (occupancy) | 2 (occupied), 8 (delayed occupied) | read only | Port 8 is the delayed output and is a separate entity |
| Room (inputs) | button: Report motion, Clear occupied (disabled by default) | 0, 15 | write only | See "Feeding Home Assistant motion into a Room" |
| Motion | binary_sensor (motion) | 0 | read only | Long motion (3) and fault (99) are not read, to limit polling |
| Door | binary_sensor (door) | 2 | read only | On means open; ports 0 and 1 are associations |
| Temperature | sensor (temperature, °C) | 0 (Temperature Output) | read only | A value of -1000 (no source) shows as unknown; pushable with tag `<Name.Temperature Output=?>` |
| Humidity | sensor (humidity, %) and dew point sensor (°C) | 0 (Humidity Output), 5 (Dewpoint Output) | read only | Pushable: `<Name.Humidity Output=?>` |
| LightLevel | sensor (no unit) and Dark binary sensor | 0 (Light Level Output), 1 (Dark Output) | read only | The Light Level scale is not documented, so no unit or illuminance class is set. Dark is on when it is dark |
| HVAC | climate | demand ports 17 (heat) and 18 (cool) | mode via the `HVACMode` property (0 Off, 1 Heat, 2 Cool, 3 Auto) | Room temp port 0, setpoint out 46 (cool 47), temporary setpoint in 31 (cool 32) |
| IntelligentPowerSupply | switches (spur power), sensors (supply and spur current, mA), binary sensors (mains power loss, tamper, spur faults) | 0 (Tamper switch), 1 (Supply Current Output), 11 (Mains Power Loss); spurs from the `Spur` property | spur power via the `RelayState1`-`RelayState4` properties | From 2.9.0, spur switches from 2.10.0. See "Power supply" |
| HeatZone | binary_sensor (opening): radiator valve | 2 (Set State) | read only | On means open. From 2.11.0; pushable |
| Boiler | binary_sensor (running) | 2 (Set State) | read only | From 2.11.0; pushable |
| AnalogueSignal | sensor | 2 (Scaled Level) | read only | From 2.11.0; pushable. Shown in °C only when the object's name contains "temperature", otherwise no unit |
| Macro | button (start), "Enabled" switch (disabled by default) | the `MacroEnabled` property | 0 Start, 8 Enable, 9 Disable | From 2.11.0. See "Macros and infrared remotes" |
| RemoteControlHandset | button per learned command | none | one input port per command | From 2.11.0. See "Macros and infrared remotes" |

Temperatures are plain degrees Celsius (for example 22.78), not tenths. A cooling setpoint of -1000 means cooling is disabled, so only Off and Heat are offered.

### Power supply

Each Idratek Intelligent Power Supply appears as a device with:

- **Spur 1 to 4 power**: switches that connect or disconnect each feed.
- **Supply current**: the total in mA.
- **Spur 1 to 4 current**: the current on each feed in mA.
- **Spur 1 to 4 fault**: on when Cortex reports a current or bus fault. Attributes show which, and whether the spur's relay is requested on.
- **Mains power loss** and **Tamper**.

**Turning a spur off removes power from every module on it**, including any sensors and relays Home Assistant relies on. Check what each spur feeds (the power supply's Behaviour menu in Cortex lists it) before using these.

- The switches do the same as the "Spur enabled" boxes in Cortex. They appear under **Configuration** on the device page, and actions aimed at a whole area or device leave them alone. Actions aimed at `all` switches, or naming them, still work.
- Do not add them to voice assistants, groups or automations unless you mean to.
- The switch shows the state Cortex is requesting. The API does not report the actual relay position, so check the spur current and fault sensors.
- If Cortex has "Node fault recovery by spur re-powering" enabled, it may react to modules going silent. This has not been tested with a spur switched off from Home Assistant.
- To reset a tripped spur, turn it off and on again. Find the fault first: the Cortex help warns that reconnecting onto a fault can blow the spur fuse.
- The `RelayState` property names come from the Cortex program rather than its help. Cortex may answer a successful write with a reply that is not JSON, so from 2.10.1 the switch relies on reading the state back.

The Cortex re-powering inputs (ports 3 to 10) are not exposed. Values are read at each poll, not pushed. Mains power loss and the fault sensors have only been seen in their normal (off) state.

### Macros and infrared remotes

Each **Macro** becomes a button that starts it. The API reply only says the request was accepted, so Home Assistant re-reads all objects afterwards to pick up what the macro changed. A macro that changes things later, after a wait, is picked up at a following poll.

A macro that is disabled in Cortex ignores its button: Cortex accepts the request but nothing runs. To enable or disable macros from Home Assistant, turn on the macro's **Enabled** switch entity under **Configuration** on its device page.

Each learned command on a **RemoteControlHandset** becomes its own button, named after the command. Cortex transmits the infrared signal, but nothing reports back, so Home Assistant cannot tell whether the equipment reacted or what state it is in. Commands added in Cortex appear after the next rescan, and removed ones become unavailable.

A macro or remote can do anything you have set up in Cortex, so check what it does before adding its button to a dashboard, automation or voice assistant. Each press sends one request and is never retried.

The Start, Enable and Disable ports and the command ports have been checked on a live controller by reading them. Running macros and sending infrared commands has not been tested on one.

## Examples in Home Assistant

Cortex objects appear as ordinary Home Assistant entities, with their own history and controls.

### Dimmer

<img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/dimmer-light.jpg" alt="Toilet lights dimmer shown as a light at 77% brightness" width="360">

### Switches (OnOffLoad)

A relay-driven light set up in Cortex as an OnOffLoad appears as a switch.

| Extractor fan | Floor lights |
|---|---|
| <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/switch.jpg" alt="Bathroom extractor fan shown as a switch that is off" width="360"> | <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/switch-floor-lights.jpg" alt="Lounge floor lights shown as a switch that is off" width="360"> |

### Motion and room occupancy

| Motion sensor | Room occupancy |
|---|---|
| <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/motion.jpg" alt="Kitchen motion sensor with detection history" width="360"> | <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/occupancy.jpg" alt="Kitchen room occupancy with history" width="360"> |

| Room occupancy (delayed) |
|---|
| <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/occupancy-delayed.jpg" alt="Kitchen delayed occupancy with history" width="360"> |

### Light level

| Light level (sensor) | Dark (binary sensor) |
|---|---|
| <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/light-level.jpg" alt="Kitchen light level sensor with 24 hours of history" width="360"> | <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/dark.jpg" alt="Kitchen Dark binary sensor that is on" width="360"> |

Dark follows the Dark level threshold set on the Cortex object.

### HVAC (climate)

| Thermostat control | Temperature, setpoint and heating history |
|---|---|
| <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/climate.jpg" alt="Lounge radiator thermostat heating towards 22 degrees" width="360"> | <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/climate-history.jpg" alt="Lounge radiator history showing room temperature, setpoint and heating periods" width="360"> |

### Temperature and humidity (sensors)

| Temperature | Humidity |
|---|---|
| <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/temperature.jpg" alt="Bathroom temperature sensor with 24 hours of history" width="360"> | <img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/humidity.jpg" alt="Bathroom humidity sensor with 24 hours of history" width="360"> |

## Install

Needs Home Assistant 2026.10.0 or later. Use version 2.5.1 or later.

On the Cortex side you need the Web Server and Cortex Mobile licences, the Web Server object enabled, a user authorised for the Web API, and each object you want in Home Assistant set to allow viewing, control and Web API.

### Home Assistant 2026.11 or later (Marketplace)

The built-in [Marketplace](https://www.home-assistant.io/integrations/marketplace/) replaces HACS.

1. Go to **Settings** > **Marketplace** and accept the warning if asked.
2. Select **Add from link**, enter `https://github.com/spellinn/idratek-cortex-ha`, then select **Add**. Connect GitHub if asked.
3. Open **Idratek Cortex** in the list and select **Install**.
4. Restart Home Assistant if a repair asks you to.

### Home Assistant 2026.10 (HACS)

1. In HACS, open the three dots menu and select **Custom repositories**.
2. Add `https://github.com/spellinn/idratek-cortex-ha` with type **Integration**.
3. Open **Idratek Cortex**, select **Download**, then restart Home Assistant.

### Manual

Copy `custom_components/idratek_cortex` from the [latest release](https://github.com/spellinn/idratek-cortex-ha/releases/latest) into `<config>/custom_components/`, then restart Home Assistant.

### Set up

Go to **Settings** > **Devices & services** > **Add integration** > **Idratek Cortex**. Enter the host, port and Web API username and password. The connection is tested before the entry is created.

<img src="https://raw.githubusercontent.com/spellinn/idratek-cortex-ha/main/docs/images/setup.jpg" alt="Connect to Idratek Cortex dialog asking for host, port, username and password" width="360">

## Update

- **Marketplace:** install the update from **Settings** > **Updates**, then restart Home Assistant. Custom repositories are checked every 48 hours with GitHub connected.
- **HACS:** open Idratek Cortex, select **Update information** from the three dots menu, then **Redownload**, and restart Home Assistant.
- **Manual:** replace the `idratek_cortex` folder and restart Home Assistant.

Your configuration and entities are kept. Updating from 2.5.0 or earlier to 2.5.1 removes the `async_get_device` deprecation warning.

From 2.6.4, a change made in Home Assistant shows within about a second, including several in quick succession. A change made in Cortex shows at the next poll unless instant updates are set up (below).

## New, renamed and removed objects

From 2.6.0 the integration re-reads the Cortex object list every 5 minutes. To do it straight away, press **Rescan objects** on the Cortex device.

- A new object of a supported type appears with its entities. No reload is needed.
- A renamed object keeps its Home Assistant name, and commands use the new Cortex name.
- A removed object's entities become unavailable. You can then delete its device.

If a new object does not appear, check that its type is in the table above and that it allows viewing, control and Web API in Cortex. The log names objects that are listed but cannot be read. On 2.5.1 or earlier, reload the integration instead.

To push a new object's changes instantly, add its entries in Cortex as described below.

## Dimming actions

From 2.8.0, Cortex dimmers have two actions that step the level up or down, like a pair of wall buttons.

| Action | What it does |
|---|---|
| `idratek_cortex.dim_up` | Raises the current level by the step, up to 100%. A light that is off comes on at the step level. |
| `idratek_cortex.dim_down` | Lowers the current level by the step, stopping at 1%. A light that is off stays off. |

`step` is optional, in percent, and defaults to 10. Each call reads the level from Cortex first, so a change made at a wall switch is picked up even if Home Assistant has not polled it yet. On/off lights are ignored.

```yaml
action: idratek_cortex.dim_up
target:
  entity_id: light.toilet_lights
data:
  step: 10
```

For a dashboard button:

```yaml
type: button
name: Dim up
icon: mdi:brightness-7
tap_action:
  action: perform-action
  perform_action: idratek_cortex.dim_up
  target:
    entity_id: light.toilet_lights
```

As with brightness set from Home Assistant, the new level becomes the dimmer's Cortex "On Level".

## Instant updates from Cortex (recommended)

Without this, a change made in Cortex shows in Home Assistant at the next poll (60 seconds by default, option range 15 to 900). With it, Cortex calls Home Assistant as soon as something changes, using its Web API Client object.

It takes two things for each object, and both are needed:

1. **A row in the URL Key List**, which says what to send.
2. **A connection from the object to the `Send` port**, which says when to send it. Adding a row does not create the connection.

### 1. Get your address and keys

In Home Assistant, open the Cortex device and press **Create push setup list** (v2.7.0 or later). A notification lists the webhook addresses and a key and value for every object that can be pushed. The same list is on the integration's **Configure** page.

The address looks like `http://<home-assistant-ip>:8123/api/webhook/idratek_cortex_<entry id>`. Cortex is a Windows application and may not resolve `.local` names, so use the IP address if a name fails.

### 2. Create one entry in Cortex

1. Add a Web API Client object (Cortex Logic, Logic Only) and open it.
2. Tick **Allow sending of messages**.
3. Choose **Add** and fill in the Request tab:

| Field | Value |
|---|---|
| Description | `HA push` |
| HTTP method | `GET` |
| ContentType | `application/json` |
| URL | the address from step 1, with nothing added |
| Enable basic authentication | unticked (the webhook only accepts requests from your local network) |

### 3. Add the URL Key List rows

Add one row for each value you want. The key names the object and the value is a tag that Cortex fills in when it sends.

| Key | Value |
|---|---|
| `Kitchen_Motion` | `<Kitchen Motion.Output=?0>` |
| `Lounge_Motion` | `<Lounge Motion.Output=?0>` |
| `Kitchen` | `<Kitchen.Occupied state output=?0>` |

Start with a few and add more later.

### 4. Connect each object to Send

Open the object and connect the output below to the `Send` port of your `HA push` entry (in the connection window use Filter **Global** and Object **Web API Client**).

| Cortex object | Tag in the value | Output to connect to `Send` | Status |
|---|---|---|---|
| Motion | `<Name.Output=?0>` | `Output` | Tested |
| Room | `<Name.Occupied state output=?0>` | `Occupied state output` | Not yet tested |
| Room, delayed (optional) | `<Name.Delayed occupied state output=?0>` | `Delayed occupied state output` | Not yet tested |
| Door | `<Name.Door output state=?0>` | `Door output state` | Not yet tested |
| Light, HomeEasyLight | `<Name.Set On (Output)=?0>` | `Set State (Output)` | Not yet tested |
| OnOffLoad | `<Name.Set On (Output)=?0>` | `Set State (Output)` | Not yet tested |
| Temperature | `<Name.Temperature Output=?>` | `Temperature Output` | Not yet tested |
| Humidity | `<Name.Humidity Output=?>` | `Humidity Output` | Not yet tested |
| LightLevel | `<Name.Light Level Output=?>`, `<Name.Dark Output=?0>` | the same outputs | Not yet tested |
| HeatZone, Boiler | `<Name.Set State (Output)=?0>` | `Set State (Output)` | Not yet tested |
| AnalogueSignal | `<Name.Scaled Level=?>` | `Scaled Level` | Not yet tested |
| IdratekDimmer1 | see below | see below | Not working yet |

Connect the state outputs shown, not the event outputs such as `On occupied` or `Trigger on door open`, which only report one direction.

**Dimmers:** leave them out of the key list for now. In testing on one dimmer, Cortex sent on each on and off command, but the `<Name.Set Level (Output)=?0>` tag gave 0 even with the light on at 77%. Home Assistant then shows the light as off for about two seconds, until it reads it back. Dimmer changes made in Cortex still appear at the next poll.

### 5. Test

Use **Test Send** in the Cortex entry. The Raw Response tab shows the address with the values filled in, and Home Assistant answers with an empty successful reply. Then change one of the objects and check that Home Assistant follows within a few seconds. To see each request, enable debug logging for `homeassistant.components.webhook` and `aiohttp.access`.

### Key rules

- Every send carries every row. Home Assistant applies the values that differ and confirms those objects with a read.
- The object's name is enough for a key. Add `.` and the port description only for a second port, such as a room's delayed occupancy (`Porch.Delayed_occupied_state_output`).
- Underscores and spaces are treated alike, and case is ignored.
- Number keys, `<IDNumber>_<port>` such as `110_0`, also work. The list uses them when a name is shared or contains characters a URL key cannot carry.
- A key that matches nothing is logged once as a warning.
- If you rename an object in Cortex, update its key and tag.
- Use `=?0` for on/off values (Cortex sends 0 or 100) and `=?` for sensor readings, which keeps the decimals.

### Other ways to call the webhook

- **One entry per object:** put `?id=<IDNumber>` on the end of the URL, with no key list, and connect the object's outputs to that entry's `Send` port. Home Assistant reads that object again. Use this for HVAC. It does not solve the dimmer case, because the read can happen before the new level is there.
- **One entry per value:** URL Key List rows `id`, `port` and `value`, where `value` is a tag.
- A JSON body such as `{"Cortex_HAAPI":{"IDNumber":"27"}}` also works. A request with nothing recognisable refreshes every object.

HVAC temperatures stay on polling. Tags are documented for the URL Key List and Parameter List values, but not for the URL field itself, so keep the URL plain.

## Feeding Home Assistant motion into a Room

Each Room has a **Report motion** button. Pressing it pulses the room's "Motion input and other PIR detectors" port, so a Home Assistant sensor counts as one more motion detector. Cortex still decides occupancy and clears it after the room's "Occupied time-out". The occupancy output itself is not written.

```yaml
alias: Porch motion to Cortex
mode: restart
triggers:
  - trigger: state
    entity_id: binary_sensor.your_motion_sensor
    to: "on"
actions:
  - repeat:
      while:
        - condition: state
          entity_id: binary_sensor.your_motion_sensor
          state: "on"
      sequence:
        - action: button.press
          target:
            entity_id: button.porch_report_motion
        - delay: "00:01:00"
```

Keep the delay shorter than the room's time-out. Trigger from your Home Assistant sensor, not the Cortex occupancy entity, to avoid a loop. The request is `POST /api/v1/json/objects/<name>?<port description>=1`, confirmed on a live controller that answered the `/Ports/` form with HTTP 405.

## Commands

All requests use HTTP Basic authentication and the `/api/v1/json/...` form of the Cortex Web API. Per the Cortex help ("Cortex API Web"), GET reads and POST changes:

- Read a port: `GET /api/v1/json/Ports/<id>/<port>`.
- Set a port (brightness, setpoint): some Cortex builds answer the documented `POST /api/v1/json/Ports/<id>?<port>=<value>` with HTTP 405 "GET action required to query port value". The integration therefore tries, in turn: `POST /json/objects/<name>?<port description>=<value>` (the form used for on and off), the Ports form, and `POST /Objects.json/<id>?<port>=<value>`. It remembers the form that works and logs it at info level. POSTing to `/Ports/<id>/<port>` is the read form and also returns 405.
- Set a property (HVAC mode): `POST /api/v1/json/Properties/<id>?HVACMode=<0-3>`.
- Trigger an input port (on, off): `POST /api/v1/json/objects/<name>?<port description>=1`, with the port set form as the fallback.
- Press a macro or remote command: a single `POST /api/v1/json/objects/<id>?<port number>=1`, with no retry or fallback, so that nothing runs twice.

## Known limitations

- Instant dimmer levels are not working yet: the Cortex tag for the level gave 0 in testing. See "Instant updates from Cortex".
- Dimmer brightness is the Cortex "On Level". Setting brightness from Home Assistant also changes the level Cortex uses the next time it turns that light on.
- HVAC mode is read from the `HVACMode` property; if the controller does not return it, the PaintString prefix (H, C, A, O) is used instead.
- Radiator valves and the boiler are read only.
- AllLight, AllHVAC, Sound, display, intercom, wall button, infrared receiver and energy meter objects, and most fault ports, are not yet implemented.
- Climate temperature properties are defined under both the legacy and the `native_` names; the legacy names stop working in Home Assistant 2027.11.
- Command formats follow the Cortex help; confirm each object type against your controller (see Troubleshooting).

## Troubleshooting

Enable debug logging for `custom_components.idratek_cortex`, or download diagnostics from the integration page (credentials and host are redacted). If a command appears to succeed but nothing changes, check the port description spelling in the object port list: Light and dimmer use "Turn On", OnOffLoad uses "Turn on".

## Development

```
pip install homeassistant pytest-homeassistant-custom-component
pytest
```

The integration protocol and port mapping are based on the [HAAPICortex guide](https://github.com/JonaZ80/HAAPICortex).
