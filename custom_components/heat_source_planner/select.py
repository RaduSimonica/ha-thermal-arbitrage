"""Select: follow the plan, or force a heat source."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import HeatSourceConfigEntry
from .control import MODES
from .coordinator import HeatSourceCoordinator
from .entity import HeatSourceEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatSourceConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([ModeSelect(entry.runtime_data)])


class ModeSelect(HeatSourceEntity, SelectEntity, RestoreEntity):
    _attr_options = list(MODES)
    _attr_icon = "mdi:swap-horizontal"

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "mode")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.add_control_listener(self._control_changed))
        last = await self.async_get_last_state()
        if last is not None and last.state in MODES:
            await self.coordinator.async_set_mode(last.state)  # acts only if Control is on

    @callback
    def _control_changed(self) -> None:
        self.async_write_ha_state()

    @property
    def current_option(self) -> str:
        return self.coordinator.mode

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_mode(option)
        self.async_write_ha_state()
