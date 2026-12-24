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

Temperatures are plain degrees Celsius (for example 22.78), not tenths. A cooling setpoint of -1000 means cooling is disabled, so only Off and Heat are offered.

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

## Instant updates from Cortex (recommended)

Polling defaults to 60 seconds (option range 15 to 900). For immediate updates, Cortex calls back into Home Assistant using its Web API Client object. The integration options page (Settings, Devices and services, Idratek Cortex, Configure) lists the exact addresses to paste into Cortex: the address you are browsing with, your configured internal URL, and the IP address. Cortex is a Windows application and may not resolve `.local` names, so use the IP address entry if a name fails.

In Cortex (steps from the Cortex help, "Web API Client Object"):

1. Add a Web API Client object (Cortex Logic, Logic Only) and open it.
2. Tick Allow sending of messages. Without it, connections cannot trigger the entries.
3. Choose Add and fill in the Request tab:
   - Description: a unique name, for example `HA Porch occupied`. Cortex names the connection ports after it.
   - HTTP method: `GET` (`POST` also works).
   - ContentType: `application/json`.
   - URL: the address from the options page with nothing added.
   - URL Key List: add the keys `id`, `port` and `value` (see below).
   - Leave Enable basic authentication unticked; the webhook is limited to your local network.
4. Use Test Send. The Raw Response tab shows the substituted URL, and Home Assistant should answer with an empty successful reply.
5. Open the object you want pushed and connect its output port to the entry's `Send` event port, using Filter Global and Object Web API Client.
6. Repeat for each object. The Web API Client cannot tell the receiver which object called it, so every object needs its own entry (and every port, if you send values).

### Fewest entries: one entry for many values

Add one entry with the plain webhook URL and, in the URL Key List, one row per value: the key names the object and the value is a tag.

| Key | Value |
|---|---|
| `Toilet_lights` | `<Toilet lights.Set Level (Output)=?0>` |
| `Kitchen_Motion` | `<Kitchen Motion.Output=?0>` |
| `Porch.Delayed_occupied_state_output` | `<Porch.Delayed occupied state output=?0>` |

Press **Create push setup list** on the Cortex device (v2.7.0) to get every key and tag for your installation as a notification, grouped by type. The options page shows the same list.

Connect each output named in a value to the same entry's `Send` port. Any change sends all the values, and Home Assistant applies the ones that differ, then confirms those objects with a read. A dimmer needs only its level, because 0 means off.

Key rules:

- The object's name is enough. Add `.` and the port description only for a second port, such as a room's delayed occupancy.
- Underscores and spaces are treated alike, and case is ignored.
- Number keys, `<IDNumber>_<port>` such as `172_13`, still work. The list uses them when a name is shared by two objects or contains characters a URL key cannot carry.
- A key that matches nothing is logged once as a warning.

### Alternative: one entry per object

Add one entry per object with `?id=<IDNumber>` on the end of the URL and no URL Key List, then connect the object's output ports to that entry's `Send` port. Home Assistant re-reads just that object, so no tags are needed. The value-carrying form below is optional.

### Value-carrying callbacks (v2.2.0)

The Cortex API Client supports tags in URL Key List values. Right-click the Value box, choose Insert Tag, and pick the object's output port. Use the `=?0` form so Cortex sends an integer (0 or 100).

| Key | Value |
|---|---|
| `id` | the object IDNumber, typed as a number |
| `port` | the output port number, typed as a number |
| `value` | a tag such as `<Porch.Occupied state output=?0>` |

Home Assistant applies the pushed value immediately, then reads the port from Cortex about 2 seconds later and keeps whatever Cortex reports. If the value is missing or cannot be parsed, or the port is not a known output, the object is simply re-read. The setup list gives the tag for every pushable object in your system.

Pushable ports: Room 2 and 8, Temperature 0, Humidity 0 and LightLevel 0 (use `=?` rather than `=?0` so the decimals are kept), LightLevel 1 (Dark, `=?0`), Motion 0, Door 2, Light and HomeEasyLight 15, OnOffLoad 16, Dimmer 15 and 13. HVAC objects send `id` only, so Home Assistant re-reads the thermostat. HVAC temperatures stay on polling.

Notes:

- Tags are documented for the URL Key List and Parameter List values. They are not confirmed to work inside the URL field itself, so keep the URL plain.
- Tags and name keys refer to the object by name. If you rename an object in Cortex, update both; the `id` stays stable.
- The older form `?id=<IDNumber>` in the URL, or a JSON body such as `{"Cortex_HAAPI":{"IDNumber":"27"}}`, still works. A push with no `id` refreshes every object.

Cortex needs the Web Server and Cortex Mobile licences, the Web Server object enabled, and each object enabled for viewing, control and Web API (help: "Enabling Object API Access").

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

## Known limitations

- Dimmer brightness is the Cortex "On Level". Setting brightness from Home Assistant also changes the level Cortex uses the next time it turns that light on.
- HVAC mode is read from the `HVACMode` property; if the controller does not return it, the PaintString prefix (H, C, A, O) is used instead.
- Analogue signal, macro, heat zone and AllLight/AllHVAC objects, and fault ports, are documented in the port data but not yet implemented as platforms.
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
