"""Sensor platform for the LEGO Power integration."""

from __future__ import annotations

from homeassistant.components.sensor import (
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

    Remaining charge (battery percentage of the configured capacity) over
    the average current of the last couple of minutes. Rough by nature.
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
