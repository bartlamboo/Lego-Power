"""Bluetooth connection manager for a single LEGO Powered Up hub."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
import time

from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    establish_connection,
)

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from . import battery, lego
from .const import (
    DEFAULT_BATTERY_CAPACITY,
    DEFAULT_RAMP_TIME,
    LEGO_HUB_CHARACTERISTIC_UUID,
    MAX_RAMP_TIME,
    MAX_SPEED,
    MIN_RAMP_TIME,
    MIN_SPEED,
)

_LOGGER = logging.getLogger(__name__)

# How many times bleak-retry-connector retries a single connection attempt.
_CONNECT_ATTEMPTS = 3

# The hub's own sensors that are read: IO type -> name used in this module.
_ANALOG_SENSORS = {lego.IO_TYPE_VOLTAGE: "voltage", lego.IO_TYPE_CURRENT: "current"}
_ANALOG_INFOS = (lego.MODE_INFO_RAW, lego.MODE_INFO_SI, lego.MODE_INFO_VALUE_FORMAT)
# A value is reported when it has moved by this fraction of its raw range.
_ANALOG_DELTA_FRACTION = 1 / 200
# The motor current changes many times a second; pass it on this often at most.
_ANALOG_NOTIFY_SECONDS = 2.0
# Speed holding: the voltage is smoothed over this long, and the motor power
# is corrected at most this often. More power draws more current, which pulls
# the voltage down further; going slowly keeps that from swinging.
_MOTOR_VOLTAGE_SECONDS = 5.0
_HOLD_SPEED_SECONDS = 2.0

# Time constant of the typical driving current behind the runtime estimate,
# and the shorter one used for a minute after the speed setting changed.
_DRIVE_CURRENT_SECONDS = 300.0
_DRIVE_RELEARN_TIME_CONSTANT = 15.0
_DRIVE_RELEARN_SECONDS = 60.0
# A reading only counts as driving when it is this far above what the hub
# takes at standstill. Without it a stale or idle reading taken while the
# motor was switched on dragged the figure down to the idle current.
_DRIVE_MARGIN_MA = 40.0
_IDLE_CURRENT_SECONDS = 30.0
# The first seconds after starting are a ramp, not the driving current.
_DRIVE_SETTLE_SECONDS = 5.0
# The voltage reading is averaged over this long before it is looked up.
_VOLTAGE_SOC_SECONDS = 20.0
# After connecting, cells that rested show a voltage that collapses within
# seconds once they are loaded again (measured: 6.9 V falling to 6.3 V in
# fifteen seconds at 23 mA). Wait this long before trusting the reading.
_VOLTAGE_SETTLE_SECONDS = 20.0
# Longest gap between two current readings that still counts as measured.
# After a longer silence the consumption in between is unknown, not assumed.
_CHARGE_GAP_SECONDS = 30.0
# The hub reports the current only when it changes. Ask for it this often as
# well, so a steady draw (a hub idling, a train at constant speed) is counted.
_CURRENT_POLL_SECONDS = 10.0

# How long to wait for the hub's first answers before asking again.
_RETRY_SECONDS = 3
_RETRY_ATTEMPTS = 3

# Time between two power steps of a soft start. Short enough to look smooth,
# long enough not to flood the Bluetooth link.
_RAMP_STEP_SECONDS = 0.1

# The alerts worth watching on a battery powered hub with a motor.
HUB_ALERTS = (
    lego.HUB_ALERT_LOW_VOLTAGE,
    lego.HUB_ALERT_HIGH_CURRENT,
    lego.HUB_ALERT_LOW_SIGNAL_STRENGTH,
    lego.HUB_ALERT_OVER_POWER,
)


class LegoPowerConnectionError(Exception):
    """Raised when the hub cannot be reached over Bluetooth."""


class LegoPowerHub:
    """Manage the BLE link to one LEGO hub and drive a single motor."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        name: str,
        port: int,
        speed: int,
        reverse: bool,
        brake_on_stop: bool,
    ) -> None:
        """Initialise the hub controller."""
        self.hass = hass
        self.address = address
        self.name = name
        self.port = port
        self.reverse = reverse
        self.brake_on_stop = brake_on_stop
        self._speed = self._clamp_speed(speed)

        self._client: BleakClientWithServiceCache | None = None
        self._lock = asyncio.Lock()
        self._running = False
        self._should_stay_connected = False
        self._callbacks: set[Callable[[], None]] = set()
        self._button_callbacks: set[Callable[[bool], None]] = set()
        self._button_pressed: bool | None = None
        self._battery_level: int | None = None
        # Soft start: the power last sent to the motor and the running ramp.
        self._ramp_time = DEFAULT_RAMP_TIME
        self._applied_power = 0
        self._ramp_task: asyncio.Task[None] | None = None
        # Hub alerts as last reported: alert type -> active.
        self._alerts: dict[int, bool] = {}
        # What the hub says is plugged into each port: port id -> IO type id.
        self._attached: dict[int, int] = {}
        # Ports the hub has explicitly reported as empty.
        self._detached: set[int] = set()
        # Self-description and last value of the hub's sensors, per port.
        self._analog: dict[int, dict] = {}
        self._analog_notified = 0.0
        self._battery_capacity = float(DEFAULT_BATTERY_CAPACITY)
        self._hold_speed = False
        # Battery voltage as the motor sees it, smoothed over a few seconds.
        self._motor_voltage: float | None = None
        self._motor_voltage_at = 0.0
        self._power_adjusted_at = 0.0
        self._chemistry = battery.CHEMISTRY_NIMH
        # Estimated charge left in the batteries (mAh); see battery.py.
        self._remaining_charge: float | None = None
        self._charge_sample: tuple[float, float] | None = None
        self._resistance = battery.DEFAULT_RESISTANCE
        self._pair: tuple[float, float, float] | None = None  # time, mV, mA
        self._voltage_soc: float | None = None
        self._voltage_soc_at = 0.0
        self._connected_at = 0.0
        # Typical current while driving (mA), learnt from the running motor.
        self._drive_current: float | None = None
        self._drive_current_at = 0.0
        # The same as electrical power (mW), for when the speed is held.
        self._drive_power: float | None = None
        # Until when the driving figures follow new readings quickly, because
        # speed, direction or speed holding changed.
        self._drive_relearn_until = 0.0
        # What the hub takes with the motor off (mA).
        self._idle_current: float | None = None
        self._idle_current_at = 0.0
        self._started_at = 0.0
        # Whether the status light was put into RGB mode on this connection.
        self._light_in_rgb_mode = False

    @staticmethod
    def _clamp_speed(value: int) -> int:
        """Clamp a speed percentage to the supported range."""
        return max(MIN_SPEED, min(MAX_SPEED, int(value)))

    @property
    def speed(self) -> int:
        """Return the configured run speed as a percentage (1-100)."""
        return self._speed

    @property
    def hold_speed(self) -> bool:
        """Return True when the power is adjusted to hold the speed."""
        return self._hold_speed

    def set_hold_speed_value(self, hold: bool) -> None:
        """Set speed holding without sending anything to the hub."""
        self._hold_speed = bool(hold)

    async def async_set_hold_speed(self, hold: bool) -> None:
        """Switch speed holding, applying it live if the motor is running."""
        self._hold_speed = bool(hold)
        if self.is_running:
            await self._apply_power()
        self._drive_setting_changed()
        self._notify()

    @property
    def applied_power(self) -> int:
        """Return the power last sent to the motor (-100..100)."""
        return self._applied_power

    @property
    def signed_power(self) -> int:
        """Return the motor power (-100..100) including direction.

        A motor without speed regulation gets a share of the battery
        voltage, so it slows down as the batteries empty. With speed holding
        on, the share is raised as the voltage drops (and lowered on fresh
        batteries), so the motor keeps seeing the same voltage for as long
        as the batteries can deliver it.
        """
        power = float(self._speed)
        if self._hold_speed and self._motor_voltage:
            power = min(
                float(MAX_SPEED),
                power * battery.REFERENCE_VOLTAGE_MV / self._motor_voltage,
            )
        power = max(1, round(power))
        return -power if self.reverse else power

    @property
    def connected(self) -> bool:
        """Return True when an active BLE connection exists."""
        return self._client is not None and self._client.is_connected

    @property
    def is_running(self) -> bool:
        """Return True when the motor has been commanded to run."""
        return self._running and self.connected

    @property
    def battery_level(self) -> int | None:
        """Return the last battery percentage the hub reported, if any.

        The value is kept across disconnects: a hub that has switched itself
        off is exactly when the last known level is worth seeing.
        """
        return self._battery_level

    @property
    def light_port(self) -> int | None:
        """Return the port of the hub's own status light, once announced."""
        for port, io_type in self._attached.items():
            if io_type == lego.IO_TYPE_RGB_LIGHT:
                return port
        return None

    async def async_set_light(self, red: int, green: int, blue: int) -> None:
        """Set the colour of the hub's status light."""
        port = self.light_port
        if port is None:
            raise LegoPowerConnectionError("This hub has not announced a light")
        if not self._light_in_rgb_mode:
            # The specification says the colour command selects the mode
            # itself. A City Hub acknowledged it and showed nothing until
            # the port had been set to RGB mode explicitly.
            await self._write(lego.set_port_mode(port, lego.RGB_LIGHT_MODE_RGB))
            self._light_in_rgb_mode = True
        await self._write(lego.set_rgb_light(port, red, green, blue))

    def _analog_value(self, name: str) -> float | None:
        for sensor in self._analog.values():
            if sensor["name"] == name:
                return sensor["value"]
        return None

    @property
    def voltage(self) -> float | None:
        """Return the battery voltage in the hub's SI unit (mV), if known."""
        return self._analog_value("voltage")

    @property
    def current(self) -> float | None:
        """Return the current drawn in the hub's SI unit (mA), if known."""
        return self._analog_value("current")

    @property
    def battery_capacity(self) -> float:
        """Return the battery capacity assumed for the runtime estimate (mAh)."""
        return self._battery_capacity

    def set_battery_capacity(self, capacity: float) -> None:
        """Set the battery capacity assumed for the runtime estimate (mAh)."""
        self._battery_capacity = float(capacity)
        self._notify()

    @property
    def chemistry(self) -> str:
        """Return the cell chemistry the estimate assumes."""
        return self._chemistry

    def set_chemistry(self, chemistry: str) -> None:
        """Set the cell chemistry; the estimate starts over from the voltage."""
        if chemistry not in battery.CHEMISTRIES or chemistry == self._chemistry:
            return
        self._chemistry = chemistry
        self._remaining_charge = None
        self._voltage_soc = None
        self._notify()

    def restore_chemistry(self, chemistry: str) -> None:
        """Set the chemistry after a restart, keeping the stored estimate."""
        if chemistry in battery.CHEMISTRIES:
            self._chemistry = chemistry

    @property
    def remaining_charge(self) -> float | None:
        """Return the estimated charge left in the batteries (mAh)."""
        return self._remaining_charge

    def set_remaining_charge(self, charge: float) -> None:
        """Carry on from a stored estimate, e.g. after a restart."""
        self._remaining_charge = max(0.0, min(self._battery_capacity, float(charge)))

    def batteries_replaced(self) -> None:
        """Assume full batteries from now on."""
        self._remaining_charge = self._battery_capacity
        self._charge_sample = None
        self._notify()

    @property
    def resistance(self) -> float:
        """Return the learnt resistance of the battery pack in ohm."""
        return self._resistance

    @property
    def drive_current(self) -> float | None:
        """Return the typical current while driving (mA), once learnt."""
        return self._drive_current

    def set_drive_current(self, current: float) -> None:
        """Carry on from a stored driving current, e.g. after a restart."""
        if current > 0:
            self._drive_current = float(current)

    @property
    def estimated_runtime(self) -> float | None:
        """Return the hours of driving the batteries still have in them.

        The estimated remaining charge over the typical current while
        driving. Deliberately not the current of this moment: that made the
        figure start absurdly high at standstill and during a soft start,
        and race down afterwards.

        With the speed held it is different. The motor power is raised as
        the voltage drops, so the train takes a constant electrical power
        and an ever larger current. Dividing by today's current would then
        promise too much; instead the energy still in the batteries (charge
        times the voltage they give over their remaining life) is divided by
        the power the train takes.
        """
        if self._remaining_charge is None:
            return None
        if self._hold_speed and self._drive_power:
            energy = self._remaining_charge * battery.REFERENCE_VOLTAGE_MV / 1000
            return energy / self._drive_power
        if self._drive_current is None or self._drive_current <= 0:
            return None
        return self._remaining_charge / self._drive_current

    def _follow_voltage(self, voltage: float) -> None:
        """Track the battery voltage and keep the speed if asked to."""
        now = time.monotonic()
        if self._motor_voltage is None:
            self._motor_voltage = voltage
        else:
            weight = min(1.0, (now - self._motor_voltage_at) / _MOTOR_VOLTAGE_SECONDS)
            self._motor_voltage += (voltage - self._motor_voltage) * weight
        self._motor_voltage_at = now

        if (
            not self._hold_speed
            or not self._running
            or (self._ramp_task is not None and not self._ramp_task.done())
            or now - self._power_adjusted_at < _HOLD_SPEED_SECONDS
        ):
            return
        target = self.signed_power
        if target != self._applied_power:
            self._power_adjusted_at = now
            self._applied_power = target
            self._send_soon([lego.set_motor_power(self.port, target)])

    def _count_charge(self, current: float) -> None:
        """Take the charge used since the previous current reading off."""
        now = time.monotonic()
        if self._charge_sample is not None and self._remaining_charge is not None:
            then, previous = self._charge_sample
            elapsed = now - then
            if 0 < elapsed <= _CHARGE_GAP_SECONDS:
                used = max(0.0, previous) * elapsed / 3600
                self._remaining_charge = max(0.0, self._remaining_charge - used)
        self._charge_sample = (now, current)

    def _drive_setting_changed(self) -> None:
        """Note that the train will now take a different current."""
        if self._running:
            now = time.monotonic()
            self._drive_relearn_until = now + _DRIVE_RELEARN_SECONDS
            self._started_at = now

    def _learn_drive_current(self, current: float) -> None:
        """Follow the current while the motor has been running for a while."""
        now = time.monotonic()
        if not self._running:
            # Standstill: learn what the hub itself takes.
            if self._idle_current is None:
                self._idle_current = current
            else:
                weight = min(1.0, (now - self._idle_current_at) / _IDLE_CURRENT_SECONDS)
                self._idle_current += (current - self._idle_current) * weight
            self._idle_current_at = now
            return
        if now - self._started_at < _DRIVE_SETTLE_SECONDS:
            return
        if self._ramp_task is not None and not self._ramp_task.done():
            return
        idle = self._idle_current if self._idle_current is not None else 0.0
        if current < idle + _DRIVE_MARGIN_MA:
            return

        power = current * self.voltage / 1000 if self.voltage else None
        if self._drive_current is None:
            self._drive_current = current
            self._drive_power = power
        else:
            constant = (
                _DRIVE_RELEARN_TIME_CONSTANT
                if now < self._drive_relearn_until
                else _DRIVE_CURRENT_SECONDS
            )
            weight = min(1.0, (now - self._drive_current_at) / constant)
            self._drive_current += (current - self._drive_current) * weight
            if power is not None:
                if self._drive_power is None:
                    self._drive_power = power
                else:
                    self._drive_power += (power - self._drive_power) * weight
        self._drive_current_at = now

    def _update_battery_estimate(self) -> None:
        """Bring the remaining charge in line with voltage and current."""
        voltage, current = self.voltage, self.current
        if voltage is None or current is None:
            return
        now = time.monotonic()

        # 1. Learn the pack resistance from a jump in the current.
        if self._pair is not None:
            then, previous_mv, previous_ma = self._pair
            if now - then <= battery.RESISTANCE_STEP_SECONDS:
                measured = battery.resistance_from_step(
                    (previous_mv, previous_ma), (voltage, current)
                )
                if measured is not None:
                    self._resistance += (measured - self._resistance) * 0.3
                    self._pair = (now, voltage, current)
            else:
                self._pair = (now, voltage, current)
        else:
            self._pair = (now, voltage, current)

        # 2 + 3. Voltage without load, looked up on the discharge curve.
        soc = battery.state_of_charge(
            self._chemistry,
            battery.open_circuit_cell_voltage(voltage, current, self._resistance),
        )
        if self._voltage_soc is None:
            self._voltage_soc = soc
        else:
            weight = min(1.0, (now - self._voltage_soc_at) / _VOLTAGE_SOC_SECONDS)
            self._voltage_soc += (soc - self._voltage_soc) * weight
        self._voltage_soc_at = now
        if now - self._connected_at < _VOLTAGE_SETTLE_SECONDS:
            return

        by_voltage = self._battery_capacity * self._voltage_soc
        if self._remaining_charge is None:
            # Nothing known yet: the voltage is the best there is.
            self._remaining_charge = by_voltage
        elif by_voltage > self._remaining_charge + battery.REPLACED_STEP * self._battery_capacity:
            # Far more than was left: fresh batteries went in.
            self._remaining_charge = by_voltage
        elif self._voltage_soc < battery.KNEE and by_voltage < self._remaining_charge:
            # Near empty the voltage is telling, and it says less is left.
            self._remaining_charge = by_voltage

    def _send_soon(self, messages: list[bytes]) -> None:
        """Send messages from a notification callback, which cannot await."""

        async def _send() -> None:
            try:
                for message in messages:
                    await self._write(message)
            except LegoPowerConnectionError:
                _LOGGER.debug("Could not send to %s", self.address, exc_info=True)

        self.hass.async_create_background_task(_send(), "lego_power send")

    def _missing_analog_requests(self) -> list[bytes]:
        """Return requests for sensor descriptions that have not arrived."""
        return [
            lego.request_mode_info(port, 0, info)
            for port, sensor in self._analog.items()
            for info in _ANALOG_INFOS
            if info not in sensor["info"]
        ]

    def _handle_mode_info(self, port: int, mode: int, info: int, payload: bytes) -> None:
        sensor = self._analog.get(port)
        if sensor is None or mode != 0 or info not in _ANALOG_INFOS:
            return
        if info == lego.MODE_INFO_VALUE_FORMAT:
            if len(payload) < 2:
                return
            sensor["info"][info] = payload[1]
        else:
            value_range = lego.parse_range(payload)
            if value_range is None or value_range[0] == value_range[1]:
                return
            sensor["info"][info] = value_range
        if not sensor["subscribed"] and all(i in sensor["info"] for i in _ANALOG_INFOS):
            raw_min, raw_max = sensor["info"][lego.MODE_INFO_RAW]
            delta = round(abs(raw_max - raw_min) * _ANALOG_DELTA_FRACTION)
            sensor["subscribed"] = True
            self._send_soon([lego.set_port_mode(port, 0, delta=delta, notify=True)])

    def _handle_port_value(self, port: int, value: bytes) -> bool:
        sensor = self._analog.get(port)
        if sensor is None or not all(i in sensor["info"] for i in _ANALOG_INFOS):
            return False
        raw = lego.decode_value(value, sensor["info"][lego.MODE_INFO_VALUE_FORMAT])
        if raw is None:
            return False
        raw_min, raw_max = sensor["info"][lego.MODE_INFO_RAW]
        si_min, si_max = sensor["info"][lego.MODE_INFO_SI]
        sensor["value"] = si_min + (raw - raw_min) * (si_max - si_min) / (raw_max - raw_min)
        if sensor["name"] == "current":
            self._count_charge(sensor["value"])
            self._learn_drive_current(sensor["value"])
        else:
            self._follow_voltage(sensor["value"])
        self._update_battery_estimate()
        now = time.monotonic()
        if now - self._analog_notified >= _ANALOG_NOTIFY_SECONDS:
            self._analog_notified = now
            self._notify()
        return True

    def alert(self, alert: int) -> bool | None:
        """Return whether ``alert`` is active, or None if never reported."""
        return self._alerts.get(alert)

    @property
    def should_stay_connected(self) -> bool:
        """Return True when the hub is meant to maintain a connection."""
        return self._should_stay_connected

    def register_callback(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Register a listener to be notified of state changes."""
        self._callbacks.add(callback)

        def _remove() -> None:
            self._callbacks.discard(callback)

        return _remove

    def register_button_callback(
        self, callback: Callable[[bool], None]
    ) -> Callable[[], None]:
        """Register a listener for the hub's own button (True = pressed)."""
        self._button_callbacks.add(callback)

        def _remove() -> None:
            self._button_callbacks.discard(callback)

        return _remove

    def _notify(self) -> None:
        """Notify all registered listeners that state changed."""
        for callback in list(self._callbacks):
            callback()

    @property
    def ramp_time(self) -> float:
        """Return the soft start time in seconds (0 = off)."""
        return self._ramp_time

    def set_ramp_time(self, seconds: float) -> None:
        """Set the soft start time; applies from the next change of power."""
        self._ramp_time = max(MIN_RAMP_TIME, min(MAX_RAMP_TIME, float(seconds)))
        self._notify()

    def _cancel_ramp(self) -> None:
        """Stop a soft start that is still under way."""
        if self._ramp_task is not None:
            self._ramp_task.cancel()
            self._ramp_task = None

    async def _apply_power(self) -> None:
        """Bring the motor to the configured power, gradually if asked to.

        A motor without speed regulation (a train motor has no tacho) jumps
        straight to the requested power and spins its wheels. The hub cannot
        ramp such a motor itself, so the power is stepped up from here.
        """
        self._cancel_ramp()
        target = self.signed_power
        start = self._applied_power
        span = abs(target - start)
        # Scale the time to the distance: the full ramp time is for going
        # from standstill to the set speed, a small speed change is quicker
        # and a reversal passes through zero and takes twice as long.
        seconds = self._ramp_time * span / max(abs(target), abs(start), 1)
        steps = round(seconds / _RAMP_STEP_SECONDS)
        if steps <= 1:
            await self._write(lego.set_motor_power(self.port, target))
            self._applied_power = target
            return
        self._ramp_task = self.hass.async_create_background_task(
            self._ramp(self.port, start, target, steps), "lego_power soft start"
        )

    async def _ramp(self, port: int, start: int, target: int, steps: int) -> None:
        """Step the motor power from ``start`` to ``target``."""
        try:
            for step in range(1, steps + 1):
                power = round(start + (target - start) * step / steps)
                await self._write(lego.set_motor_power(port, power))
                self._applied_power = power
                if step < steps:
                    await asyncio.sleep(_RAMP_STEP_SECONDS)
        except LegoPowerConnectionError as err:
            _LOGGER.debug("Soft start on %s interrupted: %s", self.address, err)

    def set_speed_value(self, speed: int) -> None:
        """Set the run speed without sending anything to the hub."""
        self._speed = self._clamp_speed(speed)

    async def async_set_speed(self, speed: int) -> None:
        """Set the run speed, applying it live if the motor is running."""
        self._speed = self._clamp_speed(speed)
        if self.is_running:
            await self._apply_power()
        self._drive_setting_changed()
        self._notify()

    def set_reverse_value(self, reverse: bool) -> None:
        """Set the direction without sending anything to the hub."""
        self.reverse = bool(reverse)

    async def async_set_reverse(self, reverse: bool) -> None:
        """Set the direction, re-applying live if the motor is running."""
        self.reverse = bool(reverse)
        if self.is_running:
            await self._apply_power()
        self._drive_setting_changed()
        self._notify()

    def set_brake_on_stop_value(self, brake: bool) -> None:
        """Set the stop behaviour without sending anything to the hub."""
        self.brake_on_stop = bool(brake)

    async def async_set_brake_on_stop(self, brake: bool) -> None:
        """Set the stop behaviour (applies on the next stop)."""
        self.brake_on_stop = bool(brake)
        self._notify()

    def set_port_value(self, port: int) -> None:
        """Set the motor port without sending anything to the hub."""
        self.port = int(port)
        # A restored value may name a port that is empty by now.
        self._select_motor_port()

    @property
    def attached(self) -> dict[int, int]:
        """Return what is plugged into the hub: port id -> IO type id."""
        return dict(self._attached)

    def _select_motor_port(self) -> bool:
        """Move to the port a motor is on when the configured one is empty.

        Only a port the hub has reported as *empty* is corrected. The hub
        announces its ports one message at a time, so "not heard about yet"
        must not count as empty. A port with something else on it (LEGO
        lights are driven with the same power command) was chosen on purpose
        and is left alone, as is a motor that is running.
        """
        if self._running or self.port not in self._detached:
            return False
        motors = sorted(
            port
            for port, io_type in self._attached.items()
            if io_type in lego.MOTOR_IO_TYPES
        )
        if not motors:
            return False
        _LOGGER.debug(
            "Port %s of %s is empty; using the motor on port %s",
            self.port,
            self.address,
            motors[0],
        )
        self.port = motors[0]
        return True

    async def async_set_port(self, port: int) -> None:
        """Change the motor port, safely handling a running motor."""
        new_port = int(port)
        if new_port == self.port:
            return
        was_running = self.is_running
        if was_running:
            # Stop the old port first so it does not keep spinning.
            self._cancel_ramp()
            await self._write(lego.stop_motor(self.port, brake=self.brake_on_stop))
            self._applied_power = 0
        self.port = new_port
        if was_running:
            await self._apply_power()
        self._notify()

    async def async_connect(self) -> None:
        """Establish the BLE connection to the hub."""
        async with self._lock:
            if self.connected:
                return

            ble_device = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            if ble_device is None:
                raise LegoPowerConnectionError(
                    f"LEGO hub {self.address} was not found; "
                    "is it powered on and in range?"
                )

            try:
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    ble_device,
                    self.name,
                    disconnected_callback=self._handle_disconnect,
                    max_attempts=_CONNECT_ATTEMPTS,
                )
            except (BleakError, asyncio.TimeoutError) as err:
                raise LegoPowerConnectionError(
                    f"Could not connect to LEGO hub {self.address}: {err}"
                ) from err

            self._client = client
            self._should_stay_connected = True
            # The hub announces every port again after each connect.
            self._attached.clear()
            self._detached.clear()
            self._analog.clear()
            self._charge_sample = None
            self._motor_voltage = None
            self._pair = None
            self._voltage_soc = None
            self._connected_at = time.monotonic()
            self._light_in_rgb_mode = False
            self._button_pressed = None

            try:
                await client.start_notify(
                    LEGO_HUB_CHARACTERISTIC_UUID, self._handle_notification
                )
            except (BleakError, asyncio.TimeoutError):
                _LOGGER.debug(
                    "Could not subscribe to notifications on %s",
                    self.address,
                    exc_info=True,
                )
            else:
                # Ask for the current state and for updates on every change.
                # Hubs only answer once notifications are on, hence the
                # `else`. Not being able to read this must never break motor
                # control.
                try:
                    for message in self._subscriptions():
                        await client.write_gatt_char(
                            LEGO_HUB_CHARACTERISTIC_UUID, message, response=False
                        )
                except (BleakError, asyncio.TimeoutError):
                    _LOGGER.debug(
                        "Could not subscribe to hub updates of %s",
                        self.address,
                        exc_info=True,
                    )

        _LOGGER.debug("Connected to LEGO hub %s (%s)", self.name, self.address)
        self._notify()
        # Background tasks: Home Assistant waits for ordinary tasks before it
        # considers itself started, and the polling loop below never ends.
        # As an ordinary task it kept the whole instance in its start-up
        # phase for the five minutes that phase is allowed to take.
        self.hass.async_create_background_task(
            self._async_request_missing(), "lego_power request missing"
        )
        self.hass.async_create_background_task(
            self._async_poll_current(client), "lego_power poll current"
        )

    async def _async_poll_current(self, client: BleakClientWithServiceCache) -> None:
        """Ask for the current regularly for as long as this connection lasts."""
        while self._client is client and client.is_connected:
            await asyncio.sleep(_CURRENT_POLL_SECONDS)
            if self._client is not client:
                return
            ports = [
                port
                for port, sensor in self._analog.items()
                if sensor["name"] == "current" and sensor["subscribed"]
            ]
            try:
                for port in ports:
                    await self._write(lego.request_port_value(port))
            except LegoPowerConnectionError:
                return

    async def _async_request_missing(self) -> None:
        """Ask once more for anything the hub has not reported yet.

        The answers to the first requests arrive in one burst right after
        connecting and some get lost on the way: seen on a City Hub behind a
        Bluetooth proxy, where two of four alerts stayed unknown until the
        next connection.
        """
        for _ in range(_RETRY_ATTEMPTS):
            await asyncio.sleep(_RETRY_SECONDS)
            messages = [
                lego.request_alert(alert)
                for alert in HUB_ALERTS
                if alert not in self._alerts
            ]
            if self._battery_level is None:
                messages.append(lego.request_battery_level())
            messages += self._missing_analog_requests()
            if not messages:
                return
            try:
                for message in messages:
                    await self._write(message)
            except LegoPowerConnectionError:
                _LOGGER.debug("Could not repeat the requests to %s", self.address)
                return

    @staticmethod
    def _subscriptions() -> list[bytes]:
        """Return the messages that make the hub report its state."""
        messages = [
            lego.enable_battery_updates(),
            lego.request_battery_level(),
            lego.enable_button_updates(),
        ]
        for alert in HUB_ALERTS:
            messages += [lego.enable_alert_updates(alert), lego.request_alert(alert)]
        return messages

    async def async_connect_safe(self) -> None:
        """Attempt to connect, swallowing connection errors."""
        try:
            await self.async_connect()
        except LegoPowerConnectionError as err:
            _LOGGER.debug("Connect attempt for %s failed: %s", self.address, err)

    async def async_disconnect(self) -> None:
        """Stop the motor and disconnect, and stay disconnected."""
        self._should_stay_connected = False
        self._cancel_ramp()
        self._applied_power = 0
        async with self._lock:
            client = self._client
            self._client = None
            self._running = False
            if client is not None and client.is_connected:
                try:
                    await client.write_gatt_char(
                        LEGO_HUB_CHARACTERISTIC_UUID,
                        lego.stop_motor(self.port, brake=self.brake_on_stop),
                        response=False,
                    )
                except (BleakError, asyncio.TimeoutError):
                    _LOGGER.debug("Error stopping motor on disconnect", exc_info=True)
                try:
                    await client.disconnect()
                except (BleakError, asyncio.TimeoutError):
                    _LOGGER.debug("Error during disconnect", exc_info=True)
        self._notify()

    async def async_set_running(self, running: bool) -> None:
        """Start or stop the motor."""
        if running:
            if not self.connected:
                await self.async_connect()
            await self._apply_power()
            if not self._running:
                self._started_at = time.monotonic()
            self._running = True
        else:
            self._cancel_ramp()
            if self.connected:
                await self._write(
                    lego.stop_motor(self.port, brake=self.brake_on_stop)
                )
            self._applied_power = 0
            self._running = False
        self._notify()

    async def async_switch_off(self) -> None:
        """Make the hub power itself down.

        The hub drops the link itself; it is picked up again as soon as it
        is switched on by hand and starts advertising.
        """
        self._cancel_ramp()
        await self._write(lego.switch_off_hub())
        self._applied_power = 0
        self._running = False
        self._notify()

    async def _write(self, data: bytes) -> None:
        """Write a raw command to the hub characteristic."""
        client = self._client
        if client is None or not client.is_connected:
            raise LegoPowerConnectionError("Not connected to the LEGO hub")
        try:
            await client.write_gatt_char(
                LEGO_HUB_CHARACTERISTIC_UUID, data, response=False
            )
        except (BleakError, asyncio.TimeoutError) as err:
            raise LegoPowerConnectionError(
                f"Failed to send command to {self.address}: {err}"
            ) from err

    def _handle_disconnect(self, _client: BleakClientWithServiceCache) -> None:
        """Handle an unexpected disconnect from the hub."""
        _LOGGER.debug("LEGO hub %s disconnected", self.address)
        self._cancel_ramp()
        self._applied_power = 0
        self._client = None
        self._running = False
        self._notify()
        if self._should_stay_connected:
            self.hass.async_create_background_task(
                self.async_connect_safe(), "lego_power reconnect"
            )

    def _handle_notification(self, _sender: int, data: bytearray) -> None:
        """Handle inbound notifications from the hub.

        Battery level, the hub button, hub alerts, port attach/detach events
        and the hub's voltage and current sensors are interpreted;
        the other payloads just keep the link active.
        """
        _LOGGER.debug("Notification from %s: %s", self.address, data.hex())
        message = bytes(data)
        level = lego.parse_battery_level(message)
        if level is not None and level != self._battery_level:
            self._battery_level = level
            self._notify()
            return

        pressed = lego.parse_button(message)
        if pressed is not None:
            # The hub answers the subscription with the current state. That
            # first report is not a press or a release, so it only sets the
            # baseline; after that every change is passed on.
            previous, self._button_pressed = self._button_pressed, pressed
            if previous is not None and previous != pressed:
                for callback in list(self._button_callbacks):
                    callback(pressed)
            return

        value = lego.parse_port_value(message)
        if value is not None:
            self._handle_port_value(*value)
            return

        mode_info = lego.parse_mode_info(message)
        if mode_info is not None:
            self._handle_mode_info(*mode_info)
            return

        alert = lego.parse_alert(message)
        if alert is not None:
            if self._alerts.get(alert[0]) != alert[1]:
                self._alerts[alert[0]] = alert[1]
                self._notify()
            return

        attached = lego.parse_attached_io(message)
        if attached is not None:
            port, event, io_type = attached
            if event == lego.IO_EVENT_DETACHED:
                self._attached.pop(port, None)
                self._detached.add(port)
                self._analog.pop(port, None)
            elif io_type is not None:
                self._attached[port] = io_type
                self._detached.discard(port)
                if io_type in _ANALOG_SENSORS and port not in self._analog:
                    self._analog[port] = {
                        "name": _ANALOG_SENSORS[io_type],
                        "info": {},
                        "subscribed": False,
                        "value": None,
                    }
                    self._send_soon(
                        [lego.request_mode_info(port, 0, i) for i in _ANALOG_INFOS]
                    )
            self._select_motor_port()
            self._notify()
