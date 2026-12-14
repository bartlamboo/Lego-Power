"""Helpers for building LEGO Wireless Protocol v3 messages.

Only the small subset of the protocol required to start and stop a motor on a
LEGO Powered Up hub, and to read its battery level, is implemented here. See
the official specification:
https://lego.github.io/lego-ble-wireless-protocol-docs/

All commands are "Port Output Commands" (message type ``0x81``) using the
``WriteDirectModeData`` sub command (``0x51``) with direct power mode (``0x00``),
which is the universal way to drive a basic motor on any Powered Up port.
"""

from __future__ import annotations

import struct

# Common message fields.
HUB_ID = 0x00
MSG_PORT_OUTPUT_COMMAND = 0x81
# Startup (execute immediately, 0x10) + completion (request feedback, 0x01).
STARTUP_AND_COMPLETION = 0x11
SUBCMD_WRITE_DIRECT_MODE_DATA = 0x51
MOTOR_POWER_MODE = 0x00

# Special power values understood by the hub.
POWER_FLOAT = 0  # Coast / let the motor spin freely.
POWER_BRAKE = 127  # Actively hold position.


def _signed_byte(value: int) -> int:
    """Return ``value`` (-128..127) as an unsigned byte (two's complement)."""
    return value & 0xFF


def _write_direct_mode_data(port: int, mode: int, payload: bytes) -> bytes:
    """Build a Port Output / WriteDirectModeData message for ``port``."""
    body = bytes(
        [
            HUB_ID,
            MSG_PORT_OUTPUT_COMMAND,
            port & 0xFF,
            STARTUP_AND_COMPLETION,
            SUBCMD_WRITE_DIRECT_MODE_DATA,
            mode & 0xFF,
        ]
    ) + payload
    # The first byte is the total message length, including itself.
    return bytes([len(body) + 1]) + body


def _port_output(port: int, payload: bytes) -> bytes:
    """Build a direct motor power message for ``port``."""
    return _write_direct_mode_data(port, MOTOR_POWER_MODE, payload)


def set_motor_power(port: int, power: int) -> bytes:
    """Build a command setting direct motor power (``-100``..``100``)."""
    power = max(-100, min(100, int(power)))
    return _port_output(port, bytes([_signed_byte(power)]))


def stop_motor(port: int, *, brake: bool = False) -> bytes:
    """Build a command stopping the motor (coast by default, or brake)."""
    value = POWER_BRAKE if brake else POWER_FLOAT
    return _port_output(port, bytes([_signed_byte(value)]))


# --- Hub properties (message type 0x01) -------------------------------------
# Section 3.4 of the specification. Used here only for the battery level,
# property 0x06 "Battery Voltage", which despite its name is a percentage
# (UInt8, 0..100).
MSG_HUB_PROPERTIES = 0x01
HUB_PROPERTY_BATTERY_VOLTAGE = 0x06
HUB_PROPERTY_OP_ENABLE_UPDATES = 0x02
HUB_PROPERTY_OP_REQUEST_UPDATE = 0x05
HUB_PROPERTY_OP_UPDATE = 0x06


HUB_PROPERTY_BUTTON = 0x02


def enable_button_updates() -> bytes:
    """Build a command making the hub report presses of its own button."""
    return _hub_property(HUB_PROPERTY_BUTTON, HUB_PROPERTY_OP_ENABLE_UPDATES)


def parse_button(data: bytes) -> bool | None:
    """Return the hub button state from an upstream message, if it is one.

    An update is ``[length, hub id, 0x01, 0x02, 0x06, state]`` with state
    ``0x01`` (pressed) or ``0x00`` (released).
    """
    if (
        len(data) < 6
        or data[2] != MSG_HUB_PROPERTIES
        or data[3] != HUB_PROPERTY_BUTTON
        or data[4] != HUB_PROPERTY_OP_UPDATE
        or data[5] not in (0x00, 0x01)
    ):
        return None
    return data[5] == 0x01


def _hub_property(prop: int, operation: int) -> bytes:
    """Build a downstream Hub Properties message without payload."""
    body = bytes([HUB_ID, MSG_HUB_PROPERTIES, prop & 0xFF, operation & 0xFF])
    return bytes([len(body) + 1]) + body


def enable_battery_updates() -> bytes:
    """Build a command making the hub report battery level changes."""
    return _hub_property(HUB_PROPERTY_BATTERY_VOLTAGE, HUB_PROPERTY_OP_ENABLE_UPDATES)


def request_battery_level() -> bytes:
    """Build a command asking the hub for its current battery level."""
    return _hub_property(HUB_PROPERTY_BATTERY_VOLTAGE, HUB_PROPERTY_OP_REQUEST_UPDATE)


def parse_battery_level(data: bytes) -> int | None:
    """Return the battery percentage from an upstream message, if it is one.

    A battery update is ``[length, hub id, 0x01, 0x06, 0x06, percentage]``.
    Any other message, or a value outside 0..100, yields ``None``.
    """
    if (
        len(data) < 6
        or data[2] != MSG_HUB_PROPERTIES
        or data[3] != HUB_PROPERTY_BATTERY_VOLTAGE
        or data[4] != HUB_PROPERTY_OP_UPDATE
    ):
        return None
    level = data[5]
    return level if 0 <= level <= 100 else None


# --- Hub attached I/O (message type 0x04) -----------------------------------
# Section 3.7. The hub sends one of these for every port right after the
# notifications are switched on, and again whenever something is plugged in
# or pulled out.
MSG_HUB_ATTACHED_IO = 0x04
IO_EVENT_DETACHED = 0x00
IO_EVENT_ATTACHED = 0x01
IO_EVENT_ATTACHED_VIRTUAL = 0x02

# IO Type IDs from section 3.7.4. The specification itself says this list is
# "NOT guaranteed up to date"; only the types named there are used here.
IO_TYPE_MOTOR = 0x0001
IO_TYPE_TRAIN_MOTOR = 0x0002
IO_TYPE_VOLTAGE = 0x0014
IO_TYPE_CURRENT = 0x0015
IO_TYPE_RGB_LIGHT = 0x0017
IO_TYPE_EXTERNAL_TACHO_MOTOR = 0x0026
IO_TYPE_INTERNAL_TACHO_MOTOR = 0x0027
MOTOR_IO_TYPES = frozenset(
    {
        IO_TYPE_MOTOR,
        IO_TYPE_TRAIN_MOTOR,
        IO_TYPE_EXTERNAL_TACHO_MOTOR,
        IO_TYPE_INTERNAL_TACHO_MOTOR,
    }
)


def parse_attached_io(data: bytes) -> tuple[int, int, int | None] | None:
    """Return ``(port, event, io_type)`` from an attached I/O message.

    ``io_type`` is ``None`` for a detach event, which carries no type.
    """
    if len(data) < 5 or data[2] != MSG_HUB_ATTACHED_IO:
        return None
    port, event = data[3], data[4]
    if event == IO_EVENT_DETACHED:
        return port, event, None
    if len(data) < 7:
        return None
    return port, event, int.from_bytes(data[5:7], "little")


# --- Hub actions (message type 0x02) ----------------------------------------
# Section 3.5.
MSG_HUB_ACTIONS = 0x02
HUB_ACTION_SWITCH_OFF = 0x01


def switch_off_hub() -> bytes:
    """Build a command that makes the hub power itself down."""
    body = bytes([HUB_ID, MSG_HUB_ACTIONS, HUB_ACTION_SWITCH_OFF])
    return bytes([len(body) + 1]) + body


# --- Hub alerts (message type 0x03) -----------------------------------------
# Section 3.6.
MSG_HUB_ALERTS = 0x03
HUB_ALERT_LOW_VOLTAGE = 0x01
HUB_ALERT_HIGH_CURRENT = 0x02
HUB_ALERT_LOW_SIGNAL_STRENGTH = 0x03
HUB_ALERT_OVER_POWER = 0x04
HUB_ALERT_OP_ENABLE_UPDATES = 0x01
HUB_ALERT_OP_REQUEST_UPDATES = 0x03
HUB_ALERT_OP_UPDATE = 0x04
HUB_ALERT_STATUS_OK = 0x00
HUB_ALERT_STATUS_ALERT = 0xFF


def _hub_alert(alert: int, operation: int) -> bytes:
    """Build a downstream Hub Alerts message."""
    body = bytes([HUB_ID, MSG_HUB_ALERTS, alert & 0xFF, operation & 0xFF])
    return bytes([len(body) + 1]) + body


def enable_alert_updates(alert: int) -> bytes:
    """Build a command making the hub report changes of ``alert``."""
    return _hub_alert(alert, HUB_ALERT_OP_ENABLE_UPDATES)


def request_alert(alert: int) -> bytes:
    """Build a command asking the hub for the current state of ``alert``."""
    return _hub_alert(alert, HUB_ALERT_OP_REQUEST_UPDATES)


def parse_alert(data: bytes) -> tuple[int, bool] | None:
    """Return ``(alert type, active)`` from an upstream alert message.

    An update is ``[length, hub id, 0x03, type, 0x04, status]`` with status
    ``0x00`` (OK) or ``0xFF`` (alert). Anything else yields ``None``.
    """
    if len(data) < 6 or data[2] != MSG_HUB_ALERTS or data[4] != HUB_ALERT_OP_UPDATE:
        return None
    if data[5] not in (HUB_ALERT_STATUS_OK, HUB_ALERT_STATUS_ALERT):
        return None
    return data[3], data[5] == HUB_ALERT_STATUS_ALERT


# --- Hub status light -------------------------------------------------------
# Appendix 6.1: "Set RGB LED into RGB mode (0x01) and set the R, G, B:
# Port ID, Startup and Completion Information, 0x51, 0x01, R, G, B".
RGB_LIGHT_MODE_RGB = 0x01


MSG_PORT_INPUT_FORMAT_SETUP = 0x41


def set_port_mode(
    port: int, mode: int, *, delta: int = 1, notify: bool = False
) -> bytes:
    """Build a Port Input Format Setup (Single) message, section 3.22.

    Puts ``port`` into ``mode``. With ``notify`` the hub reports the value
    whenever it has changed by ``delta`` raw steps.
    """
    body = bytes([HUB_ID, MSG_PORT_INPUT_FORMAT_SETUP, port & 0xFF, mode & 0xFF])
    body += max(1, int(delta)).to_bytes(4, "little") + bytes([0x01 if notify else 0x00])
    return bytes([len(body) + 1]) + body


def set_rgb_light(port: int, red: int, green: int, blue: int) -> bytes:
    """Build a command setting an RGB light to a colour (0, 0, 0 is off)."""
    rgb = bytes(max(0, min(255, int(value))) for value in (red, green, blue))
    return _write_direct_mode_data(port, RGB_LIGHT_MODE_RGB, rgb)


# --- Reading sensors --------------------------------------------------------
# A sensor describes itself: sections 3.21 (request) and 3.25 (answer) give
# the raw range, the range in SI units and how a value is encoded. Using
# those instead of fixed conversion factors keeps this independent of the
# hub model.
MSG_PORT_MODE_INFORMATION_REQUEST = 0x22
MSG_PORT_MODE_INFORMATION = 0x44
MSG_PORT_VALUE_SINGLE = 0x45
MODE_INFO_RAW = 0x01
MODE_INFO_SI = 0x03
MODE_INFO_VALUE_FORMAT = 0x80


MSG_PORT_INFORMATION_REQUEST = 0x21
PORT_INFO_VALUE = 0x00


def request_port_value(port: int) -> bytes:
    """Build a Port Information Request for the current value of ``port``."""
    body = bytes([HUB_ID, MSG_PORT_INFORMATION_REQUEST, port & 0xFF, PORT_INFO_VALUE])
    return bytes([len(body) + 1]) + body


def request_mode_info(port: int, mode: int, info: int) -> bytes:
    """Build a Port Mode Information Request."""
    body = bytes(
        [HUB_ID, MSG_PORT_MODE_INFORMATION_REQUEST, port & 0xFF, mode & 0xFF, info]
    )
    return bytes([len(body) + 1]) + body


def parse_mode_info(data: bytes) -> tuple[int, int, int, bytes] | None:
    """Return ``(port, mode, info type, payload)`` from a mode information message."""
    if len(data) < 6 or data[2] != MSG_PORT_MODE_INFORMATION:
        return None
    return data[3], data[4], data[5], bytes(data[6:])


def parse_range(payload: bytes) -> tuple[float, float] | None:
    """Return ``(min, max)`` from a RAW or SI range payload (two floats)."""
    if len(payload) < 8:
        return None
    return struct.unpack("<ff", payload[:8])


def parse_port_value(data: bytes) -> tuple[int, bytes] | None:
    """Return ``(port, value bytes)`` from a Port Value (Single) message."""
    if len(data) < 5 or data[2] != MSG_PORT_VALUE_SINGLE:
        return None
    return data[3], bytes(data[4:])


def decode_value(value: bytes, dataset_type: int) -> float | None:
    """Decode the first dataset of a port value (section 3.26.2).

    ``dataset_type`` is 0 (8 bit), 1 (16 bit), 2 (32 bit) or 3 (float).
    """
    formats = {0: "<b", 1: "<h", 2: "<i", 3: "<f"}
    fmt = formats.get(dataset_type)
    if fmt is None or len(value) < struct.calcsize(fmt):
        return None
    return float(struct.unpack(fmt, value[: struct.calcsize(fmt)])[0])
