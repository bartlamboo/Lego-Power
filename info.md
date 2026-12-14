# LEGO Power

Control **LEGO® Powered Up** motors directly over Bluetooth from Home Assistant.

Each hub becomes a device with:

- a **Motor** switch (on = run, off = stop),
- a **Speed** control (live 1–100%; default 50%),
- a **Connection** switch (connect / disconnect),
- a **Connected** status sensor,
- a **Battery** sensor and the hub's own alerts,
- the **Hub light** and **Hub button**, and
- an optional **Soft start** and a **Switch off** button.

Supports multiple hubs, auto‑reconnect, and per‑device motor port / direction /
stop‑behaviour options. Works with a local Bluetooth adapter or an ESPHome
Bluetooth proxy.

> **Tested on the LEGO Piano (21323) and on a City Hub (88009) with a train
> motor.** Running the piano motor at full speed will
> skip the piano gears — keep the Speed near the default 50%.

See the [README](https://github.com/ajachierno/Lego-Power) for setup details.
