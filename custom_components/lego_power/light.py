"""Light platform for the LEGO Power integration."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    EFFECT_OFF,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LegoPowerConfigEntry
from .entity import LegoPowerEntity
from .hub import LegoPowerConnectionError

EFFECT_BLINK = "blink"
# Seconds the light is on, and then off, while blinking.
_BLINK_HALF_PERIOD = 0.5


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

    The hub has no blinking of its own, so the "blink" effect switches the
    colour on and off from here. That makes it usable as a warning, for
    example on a low battery.
    """

    _attr_translation_key = "hub_light"
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_assumed_state = True
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = [EFFECT_OFF, EFFECT_BLINK]

    def __init__(self, hub) -> None:
        """Initialise the hub light."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_hub_light"
        self._attr_rgb_color = (255, 255, 255)
        self._attr_brightness = 255
        self._attr_is_on = None
        self._attr_effect = EFFECT_OFF
        self._blink_task: asyncio.Task[None] | None = None

    @property
    def available(self) -> bool:
        """Return True while connected to a hub that announced a light."""
        return self._hub.connected and self._hub.light_port is not None

    async def _show(self, lit: bool) -> None:
        """Send the colour to the hub, or black when not ``lit``."""
        scale = (self._attr_brightness or 0) / 255 if lit else 0
        red, green, blue = (round(c * scale) for c in self._attr_rgb_color)
        await self._hub.async_set_light(red, green, blue)

    async def _send(self, on: bool) -> None:
        try:
            await self._show(on)
        except LegoPowerConnectionError as err:
            raise HomeAssistantError(str(err)) from err
        self._attr_is_on = on
        self.async_write_ha_state()

    def _stop_blinking(self) -> None:
        if self._blink_task is not None:
            self._blink_task.cancel()
            self._blink_task = None

    async def _blink(self) -> None:
        """Switch the colour on and off until cancelled or disconnected."""
        lit = False
        try:
            while True:
                await asyncio.sleep(_BLINK_HALF_PERIOD)
                await self._show(lit)
                lit = not lit
        except LegoPowerConnectionError:
            # The hub went away; the effect ends with the connection.
            self._attr_effect = EFFECT_OFF
            self._blink_task = None

    async def async_will_remove_from_hass(self) -> None:
        """Stop blinking when the entity goes away."""
        self._stop_blinking()
        await super().async_will_remove_from_hass()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Show a colour on the hub light."""
        if ATTR_RGB_COLOR in kwargs:
            self._attr_rgb_color = kwargs[ATTR_RGB_COLOR]
        if ATTR_BRIGHTNESS in kwargs:
            self._attr_brightness = kwargs[ATTR_BRIGHTNESS]
        if ATTR_EFFECT in kwargs:
            self._attr_effect = kwargs[ATTR_EFFECT]
        self._stop_blinking()
        await self._send(True)
        if self._attr_effect == EFFECT_BLINK:
            self._blink_task = self.hass.async_create_background_task(
                self._blink(), "lego_power blink"
            )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the hub light off, which also ends a blink effect."""
        self._stop_blinking()
        self._attr_effect = EFFECT_OFF
        await self._send(False)
