"""Binary sensor platform for the LEGO Power integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LegoPowerConfigEntry, lego
from .entity import LegoPowerEntity

# Alert type -> translation key.
ALERTS = {
    lego.HUB_ALERT_LOW_VOLTAGE: "low_voltage",
    lego.HUB_ALERT_HIGH_CURRENT: "high_current",
    lego.HUB_ALERT_LOW_SIGNAL_STRENGTH: "low_signal_strength",
    lego.HUB_ALERT_OVER_POWER: "over_power",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LegoPowerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the LEGO Power binary sensors."""
    hub = entry.runtime_data
    async_add_entities(
        [LegoPowerConnectedSensor(hub)]
        + [LegoPowerAlertSensor(hub, alert, key) for alert, key in ALERTS.items()]
    )


class LegoPowerConnectedSensor(LegoPowerEntity, BinarySensorEntity):
    """Reports whether the hub is currently connected."""

    _attr_translation_key = "connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub) -> None:
        """Initialise the connectivity sensor."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_connected"

    @property
    def is_on(self) -> bool:
        """Return True when the hub is connected."""
        return self._hub.connected


class LegoPowerAlertSensor(LegoPowerEntity, BinarySensorEntity):
    """Reports one of the hub's own alerts (low voltage, high current, ...)."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub, alert: int, key: str) -> None:
        """Initialise the alert sensor."""
        super().__init__(hub)
        self._alert = alert
        self._attr_translation_key = key
        self._attr_unique_id = f"{hub.address}_alert_{key}"

    @property
    def available(self) -> bool:
        """Return True while connected and once the hub has reported it."""
        return self._hub.connected and self._hub.alert(self._alert) is not None

    @property
    def is_on(self) -> bool | None:
        """Return True while the hub reports the alert."""
        return self._hub.alert(self._alert)
