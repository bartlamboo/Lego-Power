"""Select platform for the LEGO Power integration."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import LegoPowerConfigEntry
from .battery import CHEMISTRIES
from .entity import LegoPowerEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LegoPowerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the LEGO Power selects."""
    async_add_entities([LegoPowerBatteryTypeSelect(entry.runtime_data)])


class LegoPowerBatteryTypeSelect(LegoPowerEntity, SelectEntity, RestoreEntity):
    """Which kind of cells are in the hub.

    Rechargeable and alkaline cells lose voltage in very different ways, so
    the battery estimate needs to know. The hub cannot tell them apart.
    """

    _attr_translation_key = "battery_type"
    _attr_icon = "mdi:battery-unknown"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = CHEMISTRIES

    def __init__(self, hub) -> None:
        """Initialise the battery type select."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_battery_type"

    @property
    def current_option(self) -> str:
        """Return the configured battery type."""
        return self._hub.chemistry

    async def async_added_to_hass(self) -> None:
        """Restore the last battery type set by the user, if any."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in CHEMISTRIES:
            self._hub.restore_chemistry(last.state)

    async def async_select_option(self, option: str) -> None:
        """Change the battery type."""
        self._hub.set_chemistry(option)
        self.async_write_ha_state()
