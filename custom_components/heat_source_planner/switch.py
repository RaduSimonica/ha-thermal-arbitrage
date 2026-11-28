"""Switch: let the integration set the heat source (off by default: advice only)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import HeatSourceConfigEntry
from .coordinator import HeatSourceCoordinator
from .entity import HeatSourceEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatSourceConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([ControlSwitch(entry.runtime_data)])


class ControlSwitch(HeatSourceEntity, SwitchEntity, RestoreEntity):
    _attr_icon = "mdi:auto-mode"

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "control")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.add_control_listener(self._control_changed))
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            await self.coordinator.async_set_control(True)

    @callback
    def _control_changed(self) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        return self.coordinator.control_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(False)
        self.async_write_ha_state()
