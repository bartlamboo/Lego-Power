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
            LegoPowerConsumedChargeSensor(hub),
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
    """Estimated time the batteries last at the present consumption.

    Capacity minus the charge counted since the batteries were replaced,
    over the average current of the last minute. Rough by nature.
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


class LegoPowerConsumedChargeSensor(LegoPowerEntity, RestoreSensor):
    """Charge taken from the batteries since they were last replaced.

    Counted from the measured current, and kept across restarts. Reset it
    with the "Batteries replaced" button.
    """

    _attr_translation_key = "consumed_charge"
    _attr_icon = "mdi:battery-minus-variant"
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "mAh"
    _attr_suggested_display_precision = 0
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub) -> None:
        """Initialise the consumed charge counter."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_consumed_charge"

    async def async_added_to_hass(self) -> None:
        """Carry on from the value before the restart."""
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if last is not None and last.native_value is not None:
            try:
                self._hub.set_consumed_charge(float(last.native_value))
            except (TypeError, ValueError):
                pass

    @property
    def native_value(self) -> float:
        """Return the charge used so far in mAh."""
        return round(self._hub.consumed_charge, 1)
