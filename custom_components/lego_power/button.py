"""Button platform for the LEGO Power integration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LegoPowerConfigEntry
from .entity import LegoPowerEntity
from .hub import LegoPowerConnectionError


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LegoPowerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the LEGO Power buttons."""
    async_add_entities([LegoPowerSwitchOffButton(entry.runtime_data)])


class LegoPowerSwitchOffButton(LegoPowerEntity, ButtonEntity):
    """Powers the hub down, to save its batteries.

    A hub stays on for as long as it is connected, so without this it would
    drain while sitting idle. Switching it back on needs its own button.
    """

    _attr_translation_key = "switch_off"
    _attr_icon = "mdi:power"

    def __init__(self, hub) -> None:
        """Initialise the switch-off button."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_switch_off"

    @property
    def available(self) -> bool:
        """Return True while there is a hub to switch off."""
        return self._hub.connected

    async def async_press(self) -> None:
        """Switch the hub off."""
        try:
            await self._hub.async_switch_off()
        except LegoPowerConnectionError as err:
            raise HomeAssistantError(str(err)) from err
