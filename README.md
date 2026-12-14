# LEGO Power

[![hacs_badge](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
[![Validate](https://github.com/ajachierno/Lego-Power/actions/workflows/validate.yml/badge.svg)](https://github.com/ajachierno/Lego-Power/actions/workflows/validate.yml)

A Home Assistant integration that controls **LEGO® Powered Up** motors directly
over Bluetooth Low Energy, using the
[LEGO Wireless Protocol v3](https://lego.github.io/lego-ble-wireless-protocol-docs/).

Each LEGO hub becomes a proper Home Assistant **device** with controllable
entities, so you can run and stop motors from the UI, dashboards, scripts and
automations — no helper scripts or button presses required. The integration
supports **multiple hubs**, each added as its own device.

> [!NOTE]
> **This is a personal branch** of
> [ajachierno/Lego-Power](https://github.com/ajachierno/Lego-Power), built around
> one LEGO train. On top of the original it adds experimental battery features
> (remaining charge, runtime estimate, speed holding) that were only tried on a
> City Hub with a train motor. The general additions live in the
> [`hub-features`](https://github.com/bartlamboo/Lego-Power/tree/hub-features)
> branch.

> LEGO® is a trademark of the LEGO Group, which does not sponsor, authorise or
> endorse this project.

> [!WARNING]
> **Tested on the LEGO® Piano (21323) and on a City Hub (88009) with a train
> motor.** Other Powered Up hubs and motors should work, but are unverified.
> **Do not run the piano motor at full speed —
> the gears will skip.** The default speed is a safe **50 %**; raise it carefully.

## Features

- 🎛️ **Motor switch** — turn on to run the motor, off to stop it.
- 🔌 **Connection switch** — connect or disconnect the hub from Home Assistant.
- 🏎️ **Speed control** — a live slider (1–100%); defaults to a gear-safe 50%.
- 📶 **Connected** binary sensor — shows the live Bluetooth connection status.
- 🔋 **Battery** sensor — the hub's battery level in percent, as the hub reports it.
- 🚦 **Hub alerts** — low voltage, high current, low signal strength and over
  power, as the hub itself reports them.
- 💡 **Hub light** — colour, brightness and a blink effect for the status light on the hub.
- 🔘 **Hub button** — presses of the button on the hub as an automation trigger.
- 🐢 **Soft start** — optionally ramp the motor up, so a train does not spin its wheels.
- ⏻ **Switch off** — power the hub down from Home Assistant.
- ⚡ **Voltage and current** sensors, and from those an estimate of the
  **remaining charge** and **runtime** of the batteries.
- 🎯 **Hold speed** — raise the motor power as the batteries run down.
- ➕ **Multiple devices** — add as many hubs as you like, one config entry each.
- 🔁 **Auto‑reconnect** — re‑establishes the link when the hub comes back in range.
- 🎚️ **Live device controls** — motor port, direction (Reverse toggle) and
  stop behaviour (Brake toggle) are adjustable right on the device page, no
  reconfigure dialog needed.

## How it works

LEGO Powered Up hubs (City Hub 88009, Technic Hub 88012, Boost Move Hub 88006,
etc.) expose a single BLE service (`00001623-…`) with one characteristic
(`00001624-…`). This integration sends *Port Output Commands*
(`WriteDirectModeData`, direct power mode) to start and stop the motor on the
configured port.

Home Assistant's Bluetooth stack provides the radio. If your Home Assistant host
has no Bluetooth, or the hub is out of range, an
[ESPHome Bluetooth Proxy](https://esphome.io/projects/?type=bluetooth) (such as
an ESP32) will transparently relay the connection — no extra configuration in
this integration is needed.

## Requirements

- Home Assistant **2026.3.0** or newer.
- The [Bluetooth integration](https://www.home-assistant.io/integrations/bluetooth/)
  configured (a local adapter or an ESPHome Bluetooth proxy in range of the hub).

## Installation

### HACS (recommended)

1. In HACS, search for **LEGO Power**.
2. Open it, select **Download**, and restart Home Assistant.

### Manual

Copy `custom_components/lego_power` into your Home Assistant `config/custom_components`
directory and restart.

## Setup

A powered‑on hub in range is usually **discovered automatically** — look for a
"LEGO Power" notification under *Settings → Devices & Services*.

To add one manually: **Settings → Devices & Services → Add Integration →
LEGO Power**, pick the hub, then set:

| Option | Description |
| --- | --- |
| **Name** | Friendly name for the device (e.g. `Piano`). |

That's the only setup question. Everything else is a **live control on the device page** (and remembers its value across restarts):

| Entity | What it does |
| --- | --- |
| **Motor** (switch) | Run / stop the motor. |
| **Speed** (number) | Run speed, 1–100 %. Defaults to a gear‑safe **50 %**. |
| **Soft start** (number) | Seconds to go from standstill to the set speed, so a train does not spin its wheels. **0** (default) starts at once. |
| **Hold speed** (switch) | Raise the motor power as the battery voltage drops, so the speed stays the same until the batteries can no longer deliver it. A speed of 50 % then means half of 7.2 V at the motor. |
| **Motor power** (sensor) | Power actually sent to the motor; differs from **Speed** during a soft start and while the speed is held. |
| **Reverse** (switch) | Off = forward, on = reverse direction. |
| **Brake on stop** (switch) | Off = float/coast, on = brake/hold when stopped. |
| **Motor port** (number) | Hub port the motor is on (**A=0, B=1, C=2, D=3**). Corrected automatically when the chosen port is empty and a motor is found on another one. |
| **Connection** (switch) | Connect / disconnect the hub. |
| **Switch off** (button) | Power the hub down to save its batteries. Switch it back on with its own button. |
| **Connected** (binary sensor) | Live Bluetooth connection status. |
| **Low voltage**, **High current**, **Low signal strength**, **Over power** (binary sensors) | The hub's own alerts, for example a stalled motor or nearly empty batteries. |
| **Hub light** (light) | Colour and brightness of the status light on the hub, with a **blink** effect to use as a warning (for example on a low battery). A City Hub switches the light off by itself when its button is pressed; Home Assistant is not told and keeps showing the last colour. |
| **Hub button** (event) | Fires `pressed` / `released` for the button on the hub itself, to use as an automation trigger. |
| **Voltage**, **Current** (sensors) | Battery voltage and the current drawn, from the hub's built-in sensors. |
| **Remaining charge** (sensor) | Estimated charge left in the batteries. Built from the hub's voltage and current sensors rather than its battery percentage: the voltage is corrected for load with the pack's measured internal resistance and looked up on a discharge curve, and in between the current is counted. |
| **Estimated runtime** (sensor) | Hours of driving left: **Remaining charge** over **Driving current**. With **Hold speed** on, the train takes a constant power and a growing current, so the remaining energy is divided by that power instead, which gives a shorter and more honest figure. A rough guide; it cannot see use while disconnected (for example with the remote control). |
| **Driving current** (sensor) | Typical current while the motor runs, learnt as you drive. |
| **Battery type** (select) | Rechargeable (NiMH) or alkaline. The two lose voltage very differently, and the hub cannot tell them apart. |
| **Batteries replaced** (button) | Sets the remaining charge to full. Usually not needed: a clear jump up in voltage is recognised by itself. |
| **Battery capacity** (number) | Capacity in mAh the runtime estimate assumes (default 800). |
| **Battery** (sensor) | Battery level in percent. Keeps the last reported value while the hub is off. |

> [!CAUTION]
> Full speed (100 %) will skip the LEGO Piano (21323) gears. Keep the Speed at or near the default 50 % for that set.

> **Note:** A LEGO hub only allows one Bluetooth connection at a time. If you
> were previously controlling the hub from custom ESPHome firmware, disable that
> connection first so this integration can connect.

## Replacing the old play/stop automations

If you came here from automations that pressed `button.*_play` / `button.*_stop`,
replace those actions with the motor switch, e.g.:

```yaml
# Old
- action: button.press
  target:
    entity_id: button.lego_piano_controller_play

# New
- action: switch.turn_on
  target:
    entity_id: switch.piano_motor
```

## License

[MIT](LICENSE)

## Buy me a coffee

Did you find this helpful? Consider supporting additional development:

<a href="https://www.buymeacoffee.com/ajachiernoo" target="_blank">
  <img src="https://raw.githubusercontent.com/ajachierno/Lego-Power/main/brand/bmc_button.png" alt="Buy me a coffee" height="50">
</a>

<br><br>

<a href="https://www.buymeacoffee.com/ajachiernoo" target="_blank">
  <img src="https://raw.githubusercontent.com/ajachierno/Lego-Power/main/brand/buymeacoffee_qr.png" alt="Buy me a coffee QR code" width="200">
</a>
