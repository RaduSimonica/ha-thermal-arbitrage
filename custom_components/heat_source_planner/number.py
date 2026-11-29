"""Number: prefer the heat pump up to a percentage dearer than gas (burn less gas for a little money)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import HeatSourceConfigEntry
from .coordinator import HeatSourceCoordinator
from .entity import HeatSourceEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatSourceConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([PreferHeatPumpNumber(entry.runtime_data)])


class PreferHeatPumpNumber(HeatSourceEntity, NumberEntity, RestoreEntity):
    """The heat pump counts as cheaper while it costs at most this much more than gas."""

    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:heat-pump-outline"

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "prefer_heat_pump")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            try:
                value = float(last.state)
            except ValueError:
                return
            await self.coordinator.async_set_prefer(value)

    @property
    def native_value(self) -> float:
        return self.coordinator.prefer_pct

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_prefer(value)
        self.async_write_ha_state()
