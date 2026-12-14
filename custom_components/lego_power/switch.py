"""Switch platform for the LEGO Power integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import LegoPowerConfigEntry
from .entity import LegoPowerEntity
from .hub import LegoPowerConnectionError


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LegoPowerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the LEGO Power switches."""
    hub = entry.runtime_data
    async_add_entities(
        [
            LegoPowerMotorSwitch(hub),
            LegoPowerConnectionSwitch(hub),
            LegoPowerReverseSwitch(hub),
            LegoPowerBrakeSwitch(hub),
            LegoPowerHoldSpeedSwitch(hub),
        ]
    )


class LegoPowerMotorSwitch(LegoPowerEntity, SwitchEntity):
    """Switch that runs or stops the motor."""

    _attr_translation_key = "motor"
    _attr_icon = "mdi:engine"

    def __init__(self, hub) -> None:
        """Initialise the motor switch."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_motor"

    @property
    def is_on(self) -> bool:
        """Return True when the motor is running."""
        return self._hub.is_running

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start the motor (connecting first if needed)."""
        await self._hub.async_set_running(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop the motor."""
        await self._hub.async_set_running(False)


class LegoPowerConnectionSwitch(LegoPowerEntity, SwitchEntity):
    """Switch that connects or disconnects the hub over Bluetooth."""

    _attr_translation_key = "connection"
    _attr_icon = "mdi:bluetooth"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hub) -> None:
        """Initialise the connection switch."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_connection"

    @property
    def is_on(self) -> bool:
        """Return True when the hub is connected."""
        return self._hub.connected

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Connect to the hub."""
        await self._hub.async_connect_safe()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disconnect from the hub."""
        await self._hub.async_disconnect()


class LegoPowerReverseSwitch(LegoPowerEntity, SwitchEntity, RestoreEntity):
    """Toggle the motor direction (on = reverse, off = forward)."""

    _attr_translation_key = "reverse"
    _attr_icon = "mdi:swap-horizontal"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hub) -> None:
        """Initialise the reverse toggle."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_reverse"

    @property
    def is_on(self) -> bool:
        """Return True when the direction is reversed."""
        return self._hub.reverse

    async def async_added_to_hass(self) -> None:
        """Restore the last direction set by the user, if any."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in ("on", "off"):
            self._hub.set_reverse_value(last.state == "on")

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Run the motor in reverse."""
        await self._hub.async_set_reverse(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Run the motor forward."""
        await self._hub.async_set_reverse(False)


class LegoPowerBrakeSwitch(LegoPowerEntity, SwitchEntity, RestoreEntity):
    """Toggle the stop behaviour (on = brake/hold, off = float/coast)."""

    _attr_translation_key = "brake"
    _attr_icon = "mdi:car-brake-hold"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hub) -> None:
        """Initialise the brake toggle."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_brake"

    @property
    def is_on(self) -> bool:
        """Return True when the motor brakes on stop."""
        return self._hub.brake_on_stop

    async def async_added_to_hass(self) -> None:
        """Restore the last stop behaviour set by the user, if any."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in ("on", "off"):
            self._hub.set_brake_on_stop_value(last.state == "on")

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Brake (actively hold) when the motor stops."""
        await self._hub.async_set_brake_on_stop(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Float (coast) when the motor stops."""
        await self._hub.async_set_brake_on_stop(False)


class LegoPowerHoldSpeedSwitch(LegoPowerEntity, SwitchEntity, RestoreEntity):
    """Keep the speed constant while the batteries run down.

    The motor power is raised as the battery voltage drops, so the speed
    setting keeps meaning the same thing until the batteries can no longer
    deliver it.
    """

    _attr_translation_key = "hold_speed"
    _attr_icon = "mdi:speedometer-medium"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hub) -> None:
        """Initialise the hold speed toggle."""
        super().__init__(hub)
        self._attr_unique_id = f"{hub.address}_hold_speed"

    @property
    def is_on(self) -> bool:
        """Return True when the speed is held."""
        return self._hub.hold_speed

    async def async_added_to_hass(self) -> None:
        """Restore the last choice of the user, if any."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in ("on", "off"):
            self._hub.set_hold_speed_value(last.state == "on")

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Hold the speed."""
        try:
            await self._hub.async_set_hold_speed(True)
        except LegoPowerConnectionError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Go back to a fixed motor power."""
        try:
            await self._hub.async_set_hold_speed(False)
        except LegoPowerConnectionError as err:
            raise HomeAssistantError(str(err)) from err
