"""Binary sensor: the heat pump is the source to use now."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import HeatSourceConfigEntry
from .const import HEAT_PUMP
from .coordinator import HeatSourceCoordinator
from .entity import HeatSourceEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatSourceConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([HeatPumpPreferredSensor(entry.runtime_data)])


class HeatPumpPreferredSensor(HeatSourceEntity, BinarySensorEntity):
    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "heat_pump_preferred")

    @property
    def is_on(self) -> bool | None:
        step = self.coordinator.data.now
        return None if step is None or step.source is None else step.source == HEAT_PUMP
