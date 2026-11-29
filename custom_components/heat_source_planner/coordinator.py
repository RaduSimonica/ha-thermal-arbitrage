"""Reads the prices, the forecasts and the sensors, and keeps the decision and the plan current."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_utc_time_change,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import settings, solar
from .const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_RESERVE,
    CONF_BATTERY_SOC_ENTITY,
    CONF_BUY_ENTITY,
    CONF_COP_DHW_ENTITY,
    CONF_COP_HEATING_ENTITY,
    CONF_FAILOVER_ENTITY,
    CONF_GAS_PRICE_ENTITY,
    CONF_GRID_BACK_MIN,
    CONF_GRID_CONNECTED_STATE,
    CONF_GRID_ENTITY,
    CONF_GRID_FLIP,
    CONF_GRID_LOST_MIN,
    CONF_GRID_OVERRIDES,
    CONF_GRID_STATE_ENTITY,
    CONF_HEAT_PUMP_KW,
    CONF_HEAT_PUMP_POWER_ENTITY,
    CONF_HOLD_HOURS,
    CONF_HOUSE_ENTITY,
    CONF_OUTDOOR_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_PRICE_SOURCE,
    CONF_SELL_ENTITY,
    CONF_SOLAR_POWER_ENTITY,
    CONF_SWITCH,
    CONF_SWITCH_ON,
    CONF_WEATHER_ENTITY,
    DOMAIN,
    GAS_BOILER,
    HEAT_PUMP,
    ISSUE_NO_COP_INPUT,
    MISSING_COP,
    MISSING_PRICE,
    SOURCE_SENSORS,
)
from .control import MODE_AUTO, STATE_OFF, Decision, GridWatch, decide
from .cop import CopModel, usable
from .forecast import KEEP_DAYS, POWER_UNITS, LoadProfile, parse_hourly, temperature_at
from .planner import REASON_NO_DATA, RUNNING_KW, Interval, Settings, Step, next_change, plan, solar_surplus
from .prices import PricePoint, currency_of, local_day_bounds, parse_prices

_LOGGER = logging.getLogger(__name__)

UNAVAILABLE = ("unknown", "unavailable", "")
STEP = timedelta(minutes=15)  # the grid used with price sensors (no series)
OWN_WINDOW = timedelta(seconds=60)
  # a device may confirm our switch change late, without our context


@dataclass(slots=True)
class PlanData:
    steps: list[Step] = field(default_factory=list)
    current: str | None = None  # the source that runs now, from the switch
    since: datetime | None = None
    unit: str | None = None  # e.g. "RON/kWh"
    gas_price: float | None = None
    surplus_kw: float | None = None  # available to the heat pump now
    settings: Settings | None = None
    inputs: dict[str, Any] = field(default_factory=dict)  # what the decision used, for diagnostics
    missing: list[str] = field(default_factory=list)  # why the heat pump's cost is unknown now

    @property
    def now(self) -> Step | None:
        return self.steps[0] if self.steps else None

    @property
    def currency(self) -> str | None:
        return currency_of(self.unit)

    @property
    def next_change(self) -> Step | None:
        return next_change(self.steps, self.current)


class HeatSourceCoordinator(DataUpdateCoordinator[PlanData]):
    """Decides every 15 minutes, and again when the prices or the switch change."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None)
        self.data = PlanData()
        self.options = dict(entry.options)
        self.source_type = entry.data.get(CONF_PRICE_SOURCE)
        self.price_entity: str | None = entry.data.get(CONF_PRICE_ENTITY)
        self.buy_entity: str | None = entry.data.get(CONF_BUY_ENTITY)
        self.sell_entity: str | None = entry.data.get(CONF_SELL_ENTITY)
        self.load = LoadProfile()
        self.weather_hourly: dict[int, float] = {}
        self.solar_forecast: list[solar.Interval] = []
        self.has_solar_forecast = False
        self.solar_ratio: float | None = None  # today: what the panels made / what was forecast, so far
        self.solar_ratio_day = None
        self._warned: set[str] = set()
        # Acting (the Control switch and the Mode select restore these when they are added)
        self.control_enabled = False
        self.mode = MODE_AUTO
        self.hold_until: datetime | None = None
        self.decision = Decision(STATE_OFF)
        self.actions: deque[dict[str, Any]] = deque(maxlen=20)
        self._own_contexts: deque[str] = deque(maxlen=20)
        self._requested: tuple[str, datetime] | None = None  # switch state we asked for, and when
        self._act_lock = asyncio.Lock()
        self.grid = GridWatch()
        self._grid_wakeup: Callable[[], None] | None = None
        self._control_listeners: list[Callable[[], None]] = []

    def _opt(self, key: str) -> Any:
        return self.options.get(key) or None

    # -- start ------------------------------------------------------------------

    def has_cop_input(self) -> bool:
        """Whether anything can give a COP: a temperature (sensor or forecast) or a measured COP."""
        return any(self._opt(k) for k in (CONF_OUTDOOR_ENTITY, CONF_WEATHER_ENTITY, CONF_COP_HEATING_ENTITY))

    def _update_issue(self) -> None:
        if self.has_cop_input():
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_NO_COP_INPUT)
        else:
            ir.async_create_issue(
                self.hass, DOMAIN, ISSUE_NO_COP_INPUT, is_fixable=False,
                severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_NO_COP_INPUT,
            )

    async def async_start(self) -> None:
        self._update_issue()
        watched = [
            e for e in (
                self.buy_entity if self.source_type == SOURCE_SENSORS else self.price_entity,
                self.sell_entity if self.source_type == SOURCE_SENSORS else None,
                self._opt(CONF_GAS_PRICE_ENTITY),
                self._opt(CONF_SWITCH),
                self._opt(CONF_FAILOVER_ENTITY),
                self._opt(CONF_GRID_STATE_ENTITY),
            ) if e
        ]
        if watched:
            self.config_entry.async_on_unload(
                async_track_state_change_event(self.hass, watched, self._changed)
            )
        self.config_entry.async_on_unload(
            async_track_utc_time_change(self.hass, self._tick, minute=(0, 15, 30, 45), second=2)
        )
        self.config_entry.async_on_unload(
            async_track_utc_time_change(self.hass, self._hourly, minute=5, second=30)
        )
        self.config_entry.async_on_unload(self.async_add_listener(self._updated))
        self.config_entry.async_on_unload(self._cancel_grid_wakeup)
        self.has_solar_forecast = await solar.has_forecast(self.hass)
        await self.async_refresh()
        self.config_entry.async_create_background_task(self.hass, self._refresh_forecasts(), f"{DOMAIN} forecasts")

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        if event.data["entity_id"] == self._opt(CONF_SWITCH):
            self._note_manual_flip(event)
        self.hass.async_create_task(self.async_refresh())

    # -- acting ---------------------------------------------------------------------

    @callback
    def add_control_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._control_listeners.append(listener)
        return lambda: self._control_listeners.remove(listener)

    @callback
    def _control_changed(self) -> None:
        for listener in list(self._control_listeners):
            listener()

    @callback
    def _updated(self) -> None:
        self.hass.async_create_task(self.async_act())

    @callback
    def _note_manual_flip(self, event: Event[EventStateChangedData]) -> None:
        """Someone else flipped the switch: leave it alone for a while."""
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None or old.state not in ("on", "off") or new.state not in ("on", "off"):
            return
        if old.state == new.state or new.context.id in self._own_contexts or not self.control_enabled:
            return
        now = dt_util.utcnow()
        if self._requested is not None and self._requested[0] == new.state and now - self._requested[1] < OWN_WINDOW:
            return  # our own change, confirmed late by the device (the context was lost on the way)
        hours = float(settings.get(self.options, CONF_HOLD_HOURS) or 0)
        if hours <= 0:
            return
        self.hold_until = now + timedelta(hours=hours)
        self._log("manual_flip", self._source_of(new.state), now)
        self._control_changed()

    async def async_set_control(self, enabled: bool) -> None:
        self.control_enabled = enabled
        self.hold_until = None  # a fresh start
        await self.async_act()

    async def async_set_mode(self, mode: str) -> None:
        self.mode = mode
        self.hold_until = None  # choosing a mode ends a manual hold
        await self.async_act()

    def _source_of(self, switch_state: str) -> str:
        on_means = settings.get(self.options, CONF_SWITCH_ON)
        off_means = GAS_BOILER if on_means == HEAT_PUMP else HEAT_PUMP
        return on_means if switch_state == "on" else off_means

    def _log(self, action: str, source: str | None, now: datetime, reason: str | None = None) -> None:
        self.actions.appendleft({"at": now.isoformat(), "action": action, "source": source, "reason": reason})

    async def async_act(self) -> None:
        """Set the heat source switch if the decision says so."""
        async with self._act_lock:
            now = dt_util.utcnow()
            step = self.data.now if self.data else None
            planned = step.source if step is not None and step.reason != REASON_NO_DATA else None
            failover = self._is_on(self._opt(CONF_FAILOVER_ENTITY))
            current, _ = self._current_source()
            lost_after, back_after = self._grid_delays()
            was_lost = self.grid.active
            grid_lost = self.grid.update(self._grid_connected(), now, lost_after, back_after)
            if grid_lost != was_lost:
                self._log("grid_lost" if grid_lost else "grid_back", None, now)
            self._schedule_grid_wakeup(lost_after, back_after)
            decision = decide(
                enabled=self.control_enabled, mode=self.mode, planned=planned, current=current,
                failover=failover, hold_until=self.hold_until, now=now, grid_lost=grid_lost,
                grid_overrides=bool(settings.get(self.options, CONF_GRID_OVERRIDES)),
            )
            if decision.target is not None:
                entity = self._opt(CONF_SWITCH)
                on_means = settings.get(self.options, CONF_SWITCH_ON)
                context = Context()
                self._own_contexts.append(context.id)
                self._requested = ("on" if decision.target == on_means else "off", now)
                try:
                    await self.hass.services.async_call(
                        entity.split(".")[0], "turn_on" if decision.target == on_means else "turn_off",
                        {"entity_id": entity}, blocking=True, context=context,
                    )
                except Exception:  # noqa: BLE001 - a failing switch must not stop the planner
                    self._warn(f"switch:{entity}", f"Could not set {entity}")
                    _LOGGER.debug("Setting %s failed", entity, exc_info=True)
                else:
                    reason = step.reason if decision.state != "forced" and step else decision.state
                    self._log("switched", decision.target, now, reason)
            if decision != self.decision or decision.target is not None or grid_lost != was_lost:
                self.decision = decision
                self._control_changed()

    def _grid_connected(self) -> bool | None:
        state = self.hass.states.get(self._opt(CONF_GRID_STATE_ENTITY) or "")
        if state is None or state.state in UNAVAILABLE:
            return None
        wanted = str(settings.get(self.options, CONF_GRID_CONNECTED_STATE) or "").strip().lower()
        return state.state.strip().lower() == wanted

    def _grid_delays(self) -> tuple[timedelta, timedelta]:
        return (
            timedelta(minutes=float(settings.get(self.options, CONF_GRID_LOST_MIN))),
            timedelta(minutes=float(settings.get(self.options, CONF_GRID_BACK_MIN))),
        )

    @callback
    def _cancel_grid_wakeup(self) -> None:
        if self._grid_wakeup is not None:
            self._grid_wakeup()
            self._grid_wakeup = None

    @callback
    def _schedule_grid_wakeup(self, lost_after: timedelta, back_after: timedelta) -> None:
        self._cancel_grid_wakeup()
        deadline = self.grid.next_deadline(lost_after, back_after)
        if deadline is not None:
            self._grid_wakeup = async_track_point_in_utc_time(
                self.hass, self._grid_due, deadline + timedelta(seconds=1)
            )

    @callback
    def _grid_due(self, _now: datetime) -> None:
        self._grid_wakeup = None
        self.hass.async_create_task(self.async_act())

    def _is_on(self, entity_id: str | None) -> bool:
        state = self.hass.states.get(entity_id or "")
        return state is not None and state.state == "on"

    @callback
    def _tick(self, _now: datetime) -> None:
        self.hass.async_create_task(self.async_refresh())

    @callback
    def _hourly(self, _now: datetime) -> None:
        self.config_entry.async_create_background_task(self.hass, self._refresh_forecasts(), f"{DOMAIN} forecasts")

    async def _refresh_forecasts(self) -> None:
        """Weather, solar forecast and the house's pattern: they change about once an hour."""
        await self._fetch_weather()
        if self.has_solar_forecast:
            self.solar_forecast = await solar.fetch_forecast(self.hass)
        await self._learn_load()
        await self._learn_solar_ratio()
        await self.async_refresh()

    async def _fetch_weather(self) -> None:
        entity = self._opt(CONF_WEATHER_ENTITY)
        if not entity:
            return
        try:
            response = await self.hass.services.async_call(
                "weather", "get_forecasts", {"type": "hourly"},
                target={"entity_id": entity}, blocking=True, return_response=True,
            )
        except Exception:  # noqa: BLE001 - a weather provider failing must not stop the planner
            _LOGGER.debug("Hourly forecast of %s failed", entity, exc_info=True)
            return
        hourly = parse_hourly(((response or {}).get(entity) or {}).get("forecast"))
        if hourly:
            self.weather_hourly = hourly

    async def _learn_load(self) -> None:
        """The house's usual load **without the heat pump**: the surplus is what is left with it off."""
        entity = self._opt(CONF_HOUSE_ENTITY)
        if not entity:
            return
        try:
            house = await self._statistics(entity)
            pump_entity = self._opt(CONF_HEAT_PUMP_POWER_ENTITY)
            pump = await self._statistics(pump_entity) if pump_entity and house else {}
            self.load = LoadProfile({h: max(kw - max(pump.get(h, 0.0), 0.0), 0.0) for h, kw in house.items()})
        except Exception:  # noqa: BLE001 - a recorder hiccup must not stop the planner
            _LOGGER.debug("Could not read the statistics of %s", entity, exc_info=True)

    async def _learn_solar_ratio(self) -> None:
        """Compare what the panels made in today's finished hours with the forecast for them."""
        entity = self._opt(CONF_SOLAR_POWER_ENTITY)
        if not entity or not self.solar_forecast:
            return
        tz = dt_util.get_default_time_zone()
        now = dt_util.utcnow()
        today = dt_util.as_local(now).date()
        try:
            actual = await self._statistics(entity, days=1)
        except Exception:  # noqa: BLE001 - a recorder hiccup must not stop the planner
            _LOGGER.debug("Could not read the statistics of %s", entity, exc_info=True)
            return
        day_start = local_day_bounds(today, tz)[0]
        hours = [h for h, kw in actual.items() if h >= day_start.timestamp() and h + 3600 <= now.timestamp()]
        points = [
            PricePoint(datetime.fromtimestamp(h, timezone.utc), datetime.fromtimestamp(h + 3600, timezone.utc), 0, 0)
            for h in sorted(hours)
        ]
        forecast = sum(solar.slot_kwh(points, self.solar_forecast)) if points else 0.0
        self.solar_ratio = solar.day_ratio(sum(max(actual[h], 0.0) for h in hours), forecast)
        self.solar_ratio_day = today

    async def _statistics(self, entity: str, days: int = KEEP_DAYS) -> dict[int, float]:
        """Hourly mean power (kW) of one sensor, from long-term statistics."""
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period

        end = dt_util.utcnow()
        start = end - timedelta(days=days)
        recorder = get_instance(self.hass)
        metadata = await recorder.async_add_executor_job(lambda: get_metadata(self.hass, statistic_ids={entity}))
        meta = metadata.get(entity)
        unit = meta[1]["unit_of_measurement"] if meta else None
        factor = POWER_UNITS.get(unit or "")
        if factor is None:
            self._warn(entity, f"{entity} has no long-term statistics in W or kW, so nothing can be learned from it")
            return {}
        rows = await recorder.async_add_executor_job(
            lambda: statistics_during_period(self.hass, start, end, {entity}, "hour", None, {"mean"})
        )
        return {int(r["start"]): r["mean"] * factor for r in rows.get(entity, []) if r.get("mean") is not None}

    # -- reading sensors ----------------------------------------------------------

    def _warn(self, key: str, message: str) -> None:
        if key not in self._warned:
            self._warned.add(key)
            _LOGGER.warning(message)

    def _number(self, entity_id: str | None) -> tuple[float, str | None] | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in UNAVAILABLE:
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        if value != value or abs(value) == float("inf"):
            return None
        return value, state.attributes.get("unit_of_measurement")

    def _power_kw(self, entity_id: str | None) -> float | None:
        reading = self._number(entity_id)
        if reading is None:
            return None
        value, unit = reading
        factor = POWER_UNITS.get(unit or "")
        if factor is None:
            self._warn(f"unit:{entity_id}", f"{entity_id} is in {unit}, which cannot be used (use W or kW)")
            return None
        return value * factor

    def _cop_reading(self, key: str) -> float | None:
        reading = self._number(self._opt(key))
        return usable(reading[0]) if reading else None

    def _current_source(self) -> tuple[str | None, datetime | None]:
        state: State | None = self.hass.states.get(self._opt(CONF_SWITCH) or "")
        if state is None or state.state not in ("on", "off"):
            return None, None
        return self._source_of(state.state), state.last_changed

    def _gas_price(self) -> float:
        reading = self._number(self._opt(CONF_GAS_PRICE_ENTITY))
        return reading[0] if reading is not None else float(settings.get(self.options, "gas_price"))

    def _price_points(self, now: datetime, horizon: datetime) -> tuple[list[PricePoint], str | None]:
        """Price intervals from the one in progress to the end of tomorrow."""
        if self.source_type == SOURCE_SENSORS:
            buy = self._number(self.buy_entity)
            sell = self._number(self.sell_entity)
            unit = buy[1] if buy else None
            if buy is None:
                return [], unit
            first = datetime.fromtimestamp(now.timestamp() // 900 * 900, timezone.utc)
            points = []
            start = first
            while start < horizon:
                points.append(PricePoint(start, start + STEP, buy[0], sell[0] if sell else 0.0))
                start += STEP
            return points, unit
        state = self.hass.states.get(self.price_entity or "")
        if state is None:
            return [], None
        points = [p for p in parse_prices(state.attributes.get("prices")) if p.end > now and p.start < horizon]
        return points, state.attributes.get("unit")

    # -- the decision -------------------------------------------------------------

    async def _async_update_data(self) -> PlanData:
        now = dt_util.utcnow()
        tz = dt_util.get_default_time_zone()
        today = dt_util.as_local(now).date()
        horizon = local_day_bounds(today + timedelta(days=1), tz)[1]
        points, unit = self._price_points(now, horizon)
        gas = self._gas_price()
        cfg = settings.planner_settings(self.options, gas)
        current, since = self._current_source()

        typical_kw = max(float(settings.get(self.options, CONF_HEAT_PUMP_KW)), 0.1)
        grid_kw = self._power_kw(self._opt(CONF_GRID_ENTITY))
        if grid_kw is not None and self.options.get(CONF_GRID_FLIP):
            grid_kw = -grid_kw
        hp_live = self._power_kw(self._opt(CONF_HEAT_PUMP_POWER_ENTITY))
        running = hp_live is not None and hp_live >= RUNNING_KW
        # Now: what would go to the grid if the heat pump were off.
        surplus_now = max(-grid_kw + (hp_live if running else 0.0), 0.0) if grid_kw is not None else 0.0
        outdoor = self._number(self._opt(CONF_OUTDOOR_ENTITY))
        outdoor_now = outdoor[0] if outdoor else None
        temp_now = outdoor_now if outdoor_now is not None else temperature_at(self.weather_hourly, now)
        # A measured COP sets the level now; the curve gives how it changes with the temperature.
        cop = CopModel(cfg.cop_heating, self._cop_reading(CONF_COP_HEATING_ENTITY), temp_now)
        cop_dhw = CopModel(cfg.cop_dhw, self._cop_reading(CONF_COP_DHW_ENTITY), temp_now)

        future_surplus, full_days = self._future_surplus(points[1:], now, tz)
        # Charging the battery counts as surplus now when it fills today anyway.
        battery_kw = self._power_kw(self._opt(CONF_BATTERY_POWER_ENTITY))
        battery_fills_today = dt_util.as_local(now).date() in full_days
        if grid_kw is not None and battery_kw is not None and battery_kw > 0 and battery_fills_today:
            surplus_now += battery_kw
        intervals: list[Interval] = []
        for i, p in enumerate(points):
            if i == 0:
                intervals.append(Interval(
                    p.start, p.end, p.buy, p.sell, temp_now, surplus_now, hp_live if running else typical_kw,
                    cop.measured if cop.measured is not None else cop.at(temp_now),
                    cop_dhw.measured if cop_dhw.measured is not None else cop_dhw.at(temp_now),
                ))
            else:
                temp = temperature_at(self.weather_hourly, p.start)
                if temp is None:
                    temp = outdoor_now
                intervals.append(Interval(
                    p.start, p.end, p.buy, p.sell, temp, future_surplus[i - 1], typical_kw,
                    cop.at(temp), cop_dhw.at(temp),
                ))

        steps = plan(intervals, cfg, current, since, now)
        missing = []
        if not steps or steps[0].interval.buy is None:
            missing.append(MISSING_PRICE)
        if not steps or steps[0].costs.cop is None:
            missing.append(MISSING_COP)
        return PlanData(
            steps=steps,
            current=current,
            since=since,
            unit=unit or (f"{self.hass.config.currency}/kWh" if self.hass.config.currency else None),
            gas_price=gas,
            surplus_kw=surplus_now if grid_kw is not None else None,
            settings=cfg,
            missing=missing,
            inputs={
                "grid_kw": grid_kw,
                "heat_pump_kw": hp_live,
                "heat_pump_running": running,
                "outdoor_temperature": outdoor_now,
                "battery_kw": battery_kw,
                "solar_live_kw": self._power_kw(self._opt(CONF_SOLAR_POWER_ENTITY)),
                "solar_ratio_today": self.solar_ratio,
                "battery_fills_today": battery_fills_today,
                "battery_full_days": sorted(d.isoformat() for d in full_days),
                "temperature_used_now": temp_now,
                "cop_heating_measured": cop.measured,
                "cop_dhw_measured": cop_dhw.measured,
                "cop_heating_scale": round(cop.scale, 3),
                "cop_dhw_scale": round(cop_dhw.scale, 3),
                "weather_hours": len(self.weather_hourly),
                "solar_forecast_intervals": len(self.solar_forecast),
                "house_load_days_learned": self.load.days_learned(),
                "price_intervals": len(points),
            },
        )

    def _future_surplus(self, points: list[PricePoint], now: datetime, tz) -> tuple[list[float], set]:
        """Expected sun available to the heat pump in each future interval (kW), and the days the battery fills.

        Solar forecast minus the house's usual load (without the heat pump). With a battery, the
        excess counts only on days the battery fills anyway (see ``planner.solar_surplus``).
        Without a forecast or a learned load: none.
        """
        if not points or not self.solar_forecast or not self.load:
            return [0.0] * len(points), set()
        sun = solar.slot_kwh(points, self.solar_forecast)
        hours = [(p.end - p.start).total_seconds() / 3600 for p in points]
        # The forecast can be far off (twice too low all day on 2026-11-29): the rest of today is
        # scaled by how far off it was so far today, and the next hour follows what the panels make now.
        today = dt_util.as_local(now).date()
        ratio = self.solar_ratio if self.solar_ratio_day == today else None
        if ratio is not None:
            sun = [s * ratio if dt_util.as_local(p.start).date() == today else s for s, p in zip(sun, points)]
        live_solar = self._power_kw(self._opt(CONF_SOLAR_POWER_ENTITY))
        sun = solar.follow_live(sun, points, hours[0], now, live_solar)
        loads = self.load.expected_kw((p.start for p in points), now.timestamp(), tz)
        net = [s - load * h if load is not None else 0.0 for s, load, h in zip(sun, loads, hours)]
        days = [dt_util.as_local(p.start).date() for p in points]
        soc = self._number(self._opt(CONF_BATTERY_SOC_ENTITY))
        capacity = float(self.options.get(CONF_BATTERY_CAPACITY) or 0) if soc is not None else 0.0
        reserve = float(self.options.get(CONF_BATTERY_RESERVE) or 0)
        start = capacity * min(max(soc[0], 0.0), 100.0) / 100 if soc is not None else 0.0
        kwh, full_days = solar_surplus(net, days, capacity or None, start, capacity * reserve / 100)
        return [k / h if h > 0 else 0.0 for k, h in zip(kwh, hours)], (full_days if capacity else set())
