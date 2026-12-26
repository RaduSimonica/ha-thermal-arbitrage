"""Numbers changed on the fly from a dashboard: the preference for the heat pump, the solar power that
starts and stops a run on sun, and the battery levels below which such a run does not start or ends."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import HeatSourceConfigEntry
from .const import (
    CONF_BATTERY_ENTITY,
    CONF_SOLAR_POWER_ENTITY,
    DOMAIN,
    NUM_BATTERY_START,
    NUM_BATTERY_STOP,
    NUM_PREFER,
    NUM_SUN_START,
    NUM_SUN_STOP,
)
from .coordinator import HeatSourceCoordinator
from .entity import HeatSourceEntity


@dataclass(frozen=True, slots=True)
class NumberSpec:
    key: str
    sensor: str | None  # the sensor the value is compared with: without it the number is left out
    maximum: float
    step: float
    unit: str
    icon: str


NUMBERS = (
    NumberSpec(NUM_PREFER, None, 100, 1, PERCENTAGE, "mdi:heat-pump-outline"),
    NumberSpec(NUM_SUN_START, CONF_SOLAR_POWER_ENTITY, 5, 0.1, UnitOfPower.KILO_WATT, "mdi:solar-power"),
    NumberSpec(NUM_SUN_STOP, CONF_SOLAR_POWER_ENTITY, 5, 0.1, UnitOfPower.KILO_WATT, "mdi:solar-power-variant-outline"),
    NumberSpec(NUM_BATTERY_START, CONF_BATTERY_ENTITY, 100, 1, PERCENTAGE, "mdi:battery-arrow-up"),
    NumberSpec(NUM_BATTERY_STOP, CONF_BATTERY_ENTITY, 100, 1, PERCENTAGE, "mdi:battery-arrow-down"),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatSourceConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """A level for a sensor that is not set would change nothing, so it is not offered."""
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    used = []
    for spec in NUMBERS:
        if spec.sensor is None or coordinator.options.get(spec.sensor):
            used.append(spec)
        elif entity_id := registry.async_get_entity_id("number", DOMAIN, f"{entry.entry_id}_{spec.key}"):
            registry.async_remove(entity_id)
    async_add_entities(PlannerNumber(coordinator, spec) for spec in used)


class PlannerNumber(HeatSourceEntity, NumberEntity, RestoreEntity):
    """A value of the decision; the last one comes back after a restart."""

    _attr_native_min_value = 0
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: HeatSourceCoordinator, spec: NumberSpec) -> None:
        super().__init__(coordinator, spec.key)
        self._key = spec.key
        self._attr_native_max_value = spec.maximum
        self._attr_native_step = spec.step
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_icon = spec.icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            try:
                value = float(last.state)
            except ValueError:
                return
            await self.coordinator.async_set_number(self._key, self._clamp(value))

    def _clamp(self, value: float) -> float:
        return min(max(float(value), self.native_min_value), self.native_max_value)

    @property
    def native_value(self) -> float:
        return self.coordinator.numbers[self._key]

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_number(self._key, self._clamp(value))
        self.async_write_ha_state()
