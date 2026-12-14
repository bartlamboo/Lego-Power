"""Event platform for the LEGO Power integration."""

from __future__ import annotations

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LegoPowerConfigEntry
from .entity import LegoPowerEntity

EVENT_PRESSED = "pressed"
EVENT_RELEASED = "released"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LegoPowerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the LEGO Power events."""
    async_add_entities([LegoPowerHubButtonEvent(entry.runtime_data)])


class LegoPowerHubButtonEvent(LegoPowerEntity, EventEntity):
    """Fires when the button on the hub itself is pressed or released.

    While the hub is connected a short press no longer switches it off, so
    the button is free to start an automation. A long press still does.
    """

    _attr_translation_key = "hub_button"
    _attr_device_class = EventDeviceClass.BUTTON
    _attr_event_types = [EVENT_PRESSED, EVENT_RELEASED]

    def __init__(self, hub) -> None:
        """Initialise the hub button event."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_hub_button"

    async def async_added_to_hass(self) -> None:
        """Subscribe to presses of the hub button."""
        await super().async_added_to_hass()
        self.async_on_remove(self._hub.register_button_callback(self._on_button))

    @callback
    def _on_button(self, pressed: bool) -> None:
        """Turn a button report into an event."""
        self._trigger_event(EVENT_PRESSED if pressed else EVENT_RELEASED)
        self.async_write_ha_state()
