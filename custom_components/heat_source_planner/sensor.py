"""Sensors: the recommended source, the cost of heat from each source, and the plan."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoredExtraData, RestoreEntity
from homeassistant.util import dt as dt_util

from . import HeatSourceConfigEntry
from .const import GAS_BOILER, HEAT_PUMP, SOURCES
from .control import (
    REASON_MANUAL,
    STATE_BACKUP_HEATER,
    STATE_FORCED,
    STATE_GRID_LOST,
    STATE_HP_ERROR,
    STATES,
    LastSwitch,
)
from .coordinator import HeatSourceCoordinator, PlanData
from .entity import HeatSourceEntity
from .planner import (
    REASON_BATTERY,
    REASON_CHEAPER,
    REASON_MARGIN,
    REASON_MIN_RUN,
    REASON_PREFERRED,
    REASON_SUN,
    Costs,
    Step,
)

# Every reason a switch to each source can have. The state names both, so that two switches in a row
# for the same reason (gas is cheaper, then the heat pump is) are two changes in the history.
# Margin and minimum run time keep a source: they show when, say, a forced mode ends and the plan takes it back.
SWITCH_REASONS = {
    HEAT_PUMP: (REASON_CHEAPER, REASON_SUN, REASON_PREFERRED, REASON_MIN_RUN, STATE_FORCED, REASON_MANUAL),
    GAS_BOILER: (
        REASON_CHEAPER, REASON_BATTERY, REASON_MARGIN, REASON_MIN_RUN, STATE_GRID_LOST, STATE_HP_ERROR,
        STATE_BACKUP_HEATER, STATE_FORCED, REASON_MANUAL,
    ),
}
LAST_SWITCH_STATES = tuple(f"{source}_{reason}" for source, reasons in SWITCH_REASONS.items() for reason in reasons)


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _local(moment: datetime) -> str:
    return dt_util.as_local(moment).isoformat()


def _costs(d: PlanData) -> Costs | None:
    return d.now.costs if d.now else None


@dataclass(frozen=True, kw_only=True)
class CostDescription(SensorEntityDescription):
    value_fn: Callable[[PlanData], float | None]
    per_kwh: bool = True  # unit is currency per kWh


COST_SENSORS: tuple[CostDescription, ...] = (
    CostDescription(key="heat_pump_heat_cost", value_fn=lambda d: c.heat_pump if (c := _costs(d)) else None),
    CostDescription(key="gas_boiler_heat_cost", value_fn=lambda d: c.gas_boiler if (c := _costs(d)) else None),
    CostDescription(key="electricity_price", value_fn=lambda d: c.electricity if (c := _costs(d)) else None),
    CostDescription(key="break_even_price", value_fn=lambda d: c.break_even_price if (c := _costs(d)) else None),
    CostDescription(
        key="cop_heating", per_kwh=False, value_fn=lambda d: c.cop if (c := _costs(d)) else None
    ),
    CostDescription(
        key="break_even_cop", per_kwh=False, value_fn=lambda d: c.break_even_cop if (c := _costs(d)) else None
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatSourceConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        RecommendedSourceSensor(coordinator),
        NextChangeSensor(coordinator),
        PlanSensor(coordinator),
        CheaperBySensor(coordinator),
        ControlStateSensor(coordinator),
        LastSwitchReasonSensor(coordinator),
    ]
    entities += [CostSensor(coordinator, d) for d in COST_SENSORS]
    async_add_entities(entities)


class CostSensor(HeatSourceEntity, SensorEntity):
    entity_description: CostDescription
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HeatSourceCoordinator, description: CostDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_suggested_display_precision = 4 if description.per_kwh else 2

    @property
    def native_unit_of_measurement(self) -> str | None:
        if not self.entity_description.per_kwh:
            return None
        currency = self.coordinator.data.currency
        return f"{currency}/kWh" if currency else None

    @property
    def native_value(self) -> float | None:
        return _round(self.entity_description.value_fn(self.coordinator.data))


class RecommendedSourceSensor(HeatSourceEntity, SensorEntity):
    """The source that should heat now, and why."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(SOURCES)

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "recommended_source")

    @property
    def native_value(self) -> str | None:
        step = self.coordinator.data.now
        return step.source if step else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data
        step = d.now
        return {
            "reason": step.reason if step else None,
            "running_now": d.current,
            "running_since": _local(d.since) if d.since else None,
            "sun": d.sun,
            "battery_low": d.battery_low,
            "missing": d.missing,
        }


class CheaperBySensor(HeatSourceEntity, SensorEntity):
    """How much cheaper the cheaper source is now, in % of the dearer one; attribute ``source``."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "cheaper_by")

    def _now(self) -> tuple[str | None, float | None]:
        c = _costs(self.coordinator.data)
        if c is None:
            return None, None
        return c.cheaper, c.cheaper_by

    @property
    def native_value(self) -> float | None:
        return _round(self._now()[1], 1)

    @property
    def icon(self) -> str:
        return "mdi:heat-pump" if self._now()[0] == HEAT_PUMP else "mdi:fire"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"source": self._now()[0]}


class ControlStateSensor(HeatSourceEntity, SensorEntity):
    """What the acting part does now, and what it did last."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(STATES)
    _attr_icon = "mdi:robot-outline"

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "control_state")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.add_control_listener(self._control_changed))

    @callback
    def _control_changed(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        return self.coordinator.decision.state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        last = c.actions[0] if c.actions else None
        return {
            "mode": c.mode,
            "hold_until": _local(c.hold_until) if c.hold_until else None,
            "grid_lost_since": _local(c.grid.lost_since) if c.grid.lost_since else None,
            "grid_back_since": _local(c.grid.back_since) if c.grid.back_since else None,
            "heat_pump_error_since": _local(c.heat_pump_error.lost_since) if c.heat_pump_error.lost_since else None,
            "heat_pump_ok_since": _local(c.heat_pump_error.back_since) if c.heat_pump_error.back_since else None,
            "backup_heater_since": _local(c.backup_heater.lost_since) if c.backup_heater.lost_since else None,
            "last_action": f"{last['action']}: {last['source']}" if last else None,
            "last_action_at": dt_util.as_local(dt_util.parse_datetime(last["at"])).isoformat() if last else None,
        }


class LastSwitchReasonSensor(HeatSourceEntity, SensorEntity, RestoreEntity):
    """To which source the last switch went, and why. Changes only at a switch, so its history is a log of them."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(LAST_SWITCH_STATES)

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "last_switch_reason")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.add_control_listener(self._control_changed))
        extra = await self.async_get_last_extra_data()
        kept = extra.as_dict() if extra else {}
        at = dt_util.parse_datetime(kept.get("at") or "")
        # A switch since the start is newer than what was kept.
        if self.coordinator.last_switch is None and at and kept.get("reason") in SWITCH_REASONS.get(
            kept.get("source"), ()
        ):
            self.coordinator.last_switch = LastSwitch(kept["source"], kept["reason"], at)

    @property
    def extra_restore_state_data(self) -> RestoredExtraData:
        last = self.coordinator.last_switch
        return RestoredExtraData(
            {"source": last.source, "reason": last.reason, "at": last.at.isoformat()} if last else {}
        )

    @callback
    def _control_changed(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        last = self.coordinator.last_switch
        return f"{last.source}_{last.reason}" if last else None

    @property
    def icon(self) -> str:
        last = self.coordinator.last_switch
        if last is None:
            return "mdi:swap-horizontal"
        return "mdi:heat-pump" if last.source == HEAT_PUMP else "mdi:fire"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        last = self.coordinator.last_switch
        return {
            "source": last.source if last else None,
            "reason": last.reason if last else None,
            "at": _local(last.at) if last else None,
        }


class NextChangeSensor(HeatSourceEntity, SensorEntity):
    """When the plan expects the other source to take over."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "next_change")

    @property
    def native_value(self) -> datetime | None:
        step = self.coordinator.data.next_change
        return step.interval.start if step else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        step = self.coordinator.data.next_change
        return {"source": step.source if step else None, "reason": step.reason if step else None}


def plan_row(step: Step) -> dict[str, Any]:
    iv, c = step.interval, step.costs
    return {
        "start": _local(iv.start),
        "end": _local(iv.end),
        "source": step.source,
        "reason": step.reason,
        "buy": _round(iv.buy),
        "sell": _round(iv.sell),
        "outdoor_temp": _round(iv.temperature, 1),
        "cop": _round(c.cop, 2) if c else None,
        "heat_pump_cost": _round(c.heat_pump) if c else None,
        "gas_boiler_cost": _round(c.gas_boiler) if c else None,
        "cheaper": c.cheaper if c else None,
        "cheaper_by": _round(c.cheaper_by, 1) if c else None,
        "sun": iv.sun,
        "battery_low": iv.battery_low,
    }


class PlanSensor(HeatSourceEntity, SensorEntity):
    """The plan for the rest of today and tomorrow, one row per interval, for charts.

    The state is the number of planned switches.
    """

    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"plan"})

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "plan")

    @property
    def native_value(self) -> int:
        d = self.coordinator.data
        switches, last = 0, d.current
        for step in d.steps:
            if step.source is not None and last is not None and step.source != last:
                switches += 1
            last = step.source or last
        return switches

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data
        return {
            "unit": d.unit,
            "gas_price": _round(d.gas_price),
            "plan": [plan_row(s) for s in d.steps],
        }
