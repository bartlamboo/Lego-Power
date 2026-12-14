"""Sensor platform for the LEGO Power integration."""

from __future__ import annotations

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LegoPowerConfigEntry
from .entity import LegoPowerEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LegoPowerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the LEGO Power sensors."""
    hub = entry.runtime_data
    async_add_entities(
        [
            LegoPowerBatterySensor(hub),
            LegoPowerVoltageSensor(hub),
            LegoPowerCurrentSensor(hub),
            LegoPowerMotorPowerSensor(hub),
            LegoPowerRemainingChargeSensor(hub),
            LegoPowerDriveCurrentSensor(hub),
            LegoPowerRuntimeSensor(hub),
        ]
    )


class LegoPowerBatterySensor(LegoPowerEntity, SensorEntity):
    """Reports the hub's battery level as the hub itself reports it."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub) -> None:
        """Initialise the battery sensor."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_battery"

    @property
    def available(self) -> bool:
        """Return True once the hub has reported a level at least once."""
        return self._hub.battery_level is not None

    @property
    def native_value(self) -> int | None:
        """Return the last reported battery percentage."""
        return self._hub.battery_level


class LegoPowerVoltageSensor(LegoPowerEntity, SensorEntity):
    """Battery voltage, from the hub's built-in voltage sensor."""

    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfElectricPotential.MILLIVOLT
    _attr_suggested_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_suggested_display_precision = 2
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub) -> None:
        """Initialise the voltage sensor."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_voltage"

    @property
    def available(self) -> bool:
        """Return True while connected and a value has arrived."""
        return self._hub.connected and self._hub.voltage is not None

    @property
    def native_value(self) -> float | None:
        """Return the battery voltage in millivolts."""
        value = self._hub.voltage
        return None if value is None else round(value)


class LegoPowerCurrentSensor(LegoPowerEntity, SensorEntity):
    """Current drawn from the batteries, from the hub's current sensor."""

    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.MILLIAMPERE
    _attr_suggested_display_precision = 0
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub) -> None:
        """Initialise the current sensor."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_current"

    @property
    def available(self) -> bool:
        """Return True while connected and a value has arrived."""
        return self._hub.connected and self._hub.current is not None

    @property
    def native_value(self) -> float | None:
        """Return the current in milliamperes."""
        value = self._hub.current
        return None if value is None else round(value)


class LegoPowerRuntimeSensor(LegoPowerEntity, SensorEntity):
    """Estimated driving time the batteries still have in them.

    The estimated remaining charge over the typical current while driving.
    Rough by nature.
    """

    _attr_translation_key = "estimated_runtime"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_suggested_display_precision = 1
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub) -> None:
        """Initialise the runtime estimate."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_estimated_runtime"

    @property
    def available(self) -> bool:
        """Return True while connected and an estimate can be made."""
        return self._hub.connected and self._hub.estimated_runtime is not None

    @property
    def native_value(self) -> float | None:
        """Return the estimated runtime in hours."""
        value = self._hub.estimated_runtime
        return None if value is None else round(value, 2)


class LegoPowerRemainingChargeSensor(LegoPowerEntity, RestoreSensor):
    """Estimated charge left in the batteries.

    From the load-corrected voltage and the counted current; how is
    explained in battery.py. Kept across restarts.
    """

    _attr_translation_key = "remaining_charge"
    _attr_icon = "mdi:battery-heart-variant"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "mAh"
    _attr_suggested_display_precision = 0
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub) -> None:
        """Initialise the remaining charge sensor."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_remaining_charge"

    async def async_added_to_hass(self) -> None:
        """Carry on from the estimate before the restart."""
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if last is not None and last.native_value is not None:
            try:
                self._hub.set_remaining_charge(float(last.native_value))
            except (TypeError, ValueError):
                pass

    @property
    def available(self) -> bool:
        """Return True once there is an estimate."""
        return self._hub.remaining_charge is not None

    @property
    def native_value(self) -> float | None:
        """Return the estimated remaining charge in mAh."""
        value = self._hub.remaining_charge
        return None if value is None else round(value, 1)


class LegoPowerDriveCurrentSensor(LegoPowerEntity, RestoreSensor):
    """Typical current while driving, which the runtime estimate divides by."""

    _attr_translation_key = "drive_current"
    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.MILLIAMPERE
    _attr_suggested_display_precision = 0
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub) -> None:
        """Initialise the driving current sensor."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_drive_current"

    async def async_added_to_hass(self) -> None:
        """Carry on from the value learnt before the restart."""
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if last is not None and last.native_value is not None:
            try:
                self._hub.set_drive_current(float(last.native_value))
            except (TypeError, ValueError):
                pass

    @property
    def available(self) -> bool:
        """Return True once the train has driven long enough to learn it."""
        return self._hub.drive_current is not None

    @property
    def native_value(self) -> float | None:
        """Return the typical driving current in mA."""
        value = self._hub.drive_current
        return None if value is None else round(value)


class LegoPowerMotorPowerSensor(LegoPowerEntity, SensorEntity):
    """Power actually sent to the motor.

    Differs from the speed setting during a soft start and while the speed
    is being held against a dropping battery voltage.
    """

    _attr_translation_key = "motor_power"
    _attr_icon = "mdi:engine"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub) -> None:
        """Initialise the motor power sensor."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_motor_power"

    @property
    def available(self) -> bool:
        """Return True while connected."""
        return self._hub.connected

    @property
    def native_value(self) -> int:
        """Return the motor power in percent (negative in reverse)."""
        return self._hub.applied_power
