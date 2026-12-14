"""Light platform for the LEGO Power integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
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
    """Set up the LEGO Power lights."""
    async_add_entities([LegoPowerHubLight(entry.runtime_data)])


class LegoPowerHubLight(LegoPowerEntity, LightEntity):
    """The status light on the hub itself.

    The hub does not report the colour it shows, so the state here is what
    was last asked for; until then it is unknown.
    """

    _attr_translation_key = "hub_light"
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_assumed_state = True

    def __init__(self, hub) -> None:
        """Initialise the hub light."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_hub_light"
        self._attr_rgb_color = (255, 255, 255)
        self._attr_brightness = 255
        self._attr_is_on = None

    @property
    def available(self) -> bool:
        """Return True while connected to a hub that announced a light."""
        return self._hub.connected and self._hub.light_port is not None

    async def _send(self, on: bool) -> None:
        scale = (self._attr_brightness or 0) / 255 if on else 0
        red, green, blue = (round(c * scale) for c in self._attr_rgb_color)
        try:
            await self._hub.async_set_light(red, green, blue)
        except LegoPowerConnectionError as err:
            raise HomeAssistantError(str(err)) from err
        self._attr_is_on = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Show a colour on the hub light."""
        if ATTR_RGB_COLOR in kwargs:
            self._attr_rgb_color = kwargs[ATTR_RGB_COLOR]
        if ATTR_BRIGHTNESS in kwargs:
            self._attr_brightness = kwargs[ATTR_BRIGHTNESS]
        await self._send(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the hub light off."""
        await self._send(False)
