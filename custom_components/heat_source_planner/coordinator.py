"""Reads the prices, the weather forecast and the sensors, and keeps the decision and the plan current."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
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

from . import settings
from .const import (
    CONF_BACKUP_HEATER_ENTITIES,
    CONF_BACKUP_HEATER_GAS_MIN,
    CONF_BACKUP_HEATER_MIN,
    CONF_BATTERY_ENTITY,
    CONF_BUY_ENTITY,
    CONF_COP_HEATING,
    CONF_COP_HEATING_ENTITY,
    CONF_DEFROST_ENTITY,
    CONF_FAILOVER_ENTITY,
    CONF_GAS_PRICE_ENTITY,
    CONF_GRID_BACK_MIN,
    CONF_GRID_CONNECTED_STATE,
    CONF_GRID_LOST_MIN,
    CONF_GRID_OVERRIDES,
    CONF_GRID_STATE_ENTITY,
    CONF_HOLD_HOURS,
    CONF_HP_ERROR_ENTITIES,
    CONF_HP_ERROR_MIN,
    CONF_HP_OK_MIN,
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
    LEGACY_SUN_KW,
    MISSING_COP,
    MISSING_PRICE,
    NUM_BATTERY_START,
    NUM_BATTERY_STOP,
    NUM_PREFER,
    NUM_SUN_START,
    NUM_SUN_STOP,
    NUMBER_DEFAULTS,
    SOURCE_SENSORS,
)
from .control import (
    MODE_AUTO,
    REASON_MANUAL,
    STATE_FOLLOWING,
    STATE_OFF,
    Decision,
    LastSwitch,
    Watch,
    any_fault,
    decide,
)
from .cop import CopHistory, CopModel, CopSpan, usable
from .forecast import POWER_UNITS, parse_hourly, temperature_at
from .planner import REASON_NO_DATA, Interval, Settings, Step, battery_low, next_change, plan, sunny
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
    sun: bool = False  # the sun shines enough now
    battery_low: bool = False  # the battery is too low to run on the sun now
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
        self.weather_hourly: dict[int, float] = {}
        self._sunny = False  # the sun shone at the last decision (it ends only below the stop level)
        self._warned: set[str] = set()
        # Acting (the Control switch and the Mode select restore these when they are added)
        self.control_enabled = False
        self.mode = MODE_AUTO
        # Values of the number entities (they restore them when they are added)
        self.numbers: dict[str, float] = dict(NUMBER_DEFAULTS)
        if (legacy := entry.options.get(LEGACY_SUN_KW)) not in (None, ""):  # the option before 0.5
            self.numbers[NUM_SUN_START] = float(legacy)
            self.numbers[NUM_SUN_STOP] = round(float(legacy) * 0.75, 2)
        self.hold_until: datetime | None = None
        # The source that runs and since when, kept through restarts and the switch's reconnects
        # (its own last change is then the moment it came back, not when the source started).
        self.source_since: tuple[str, datetime] | None = None
        self.cop_history = CopHistory()
        self.decision = Decision(STATE_OFF)
        self.actions: deque[dict[str, Any]] = deque(maxlen=20)
        self.last_switch: LastSwitch | None = None  # the last real change of source, and why
        self._own_contexts: deque[str] = deque(maxlen=20)
        self._requested: tuple[str, datetime] | None = None  # switch state we asked for, and when
        self._act_lock = asyncio.Lock()
        self.grid = Watch()
        self.heat_pump_error = Watch()  # "connected" = no error
        self.backup_heater = Watch()  # "connected" = the backup heater is off
        self._wakeup: Callable[[], None] | None = None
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
                self._opt(CONF_DEFROST_ENTITY),
                *self._entities(CONF_HP_ERROR_ENTITIES),
                *self._entities(CONF_BACKUP_HEATER_ENTITIES),
            ) if e
        ]
        if watched:
            self.config_entry.async_on_unload(
                async_track_state_change_event(self.hass, watched, self._changed)
            )
        levels = [e for e in (self._opt(CONF_SOLAR_POWER_ENTITY), self._opt(CONF_BATTERY_ENTITY)) if e]
        if levels:
            self.config_entry.async_on_unload(
                async_track_state_change_event(self.hass, levels, self._level_changed)
            )
        if cop_entity := self._opt(CONF_COP_HEATING_ENTITY):
            self.config_entry.async_on_unload(
                async_track_state_change_event(self.hass, [cop_entity], self._cop_changed)
            )
        self.config_entry.async_on_unload(
            async_track_utc_time_change(self.hass, self._tick, minute=(0, 15, 30, 45), second=2)
        )
        self.config_entry.async_on_unload(
            async_track_utc_time_change(self.hass, self._hourly, minute=5, second=30)
        )
        self.config_entry.async_on_unload(self.async_add_listener(self._updated))
        self.config_entry.async_on_unload(self._cancel_wakeup)
        await self.async_refresh()
        self.config_entry.async_create_background_task(self.hass, self._refresh_weather(), f"{DOMAIN} weather")

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        if event.data["entity_id"] == self._opt(CONF_SWITCH):
            self._note_manual_flip(event)
        self.hass.async_create_task(self.async_refresh())

    @callback
    def _level_changed(self, _event: Event[EventStateChangedData]) -> None:
        """Solar power and the battery change often: decide again only when a start or stop level is crossed."""
        if self.data is None:
            return
        _, sun, _, low = self._levels()
        if (sun, low) != (self.data.sun, self.data.battery_low):
            self.hass.async_create_task(self.async_refresh())

    @callback
    def _cop_changed(self, _event: Event[EventStateChangedData]) -> None:
        """Only noted: a live COP changes several times a minute, and one reading decides nothing."""
        self._observe_cop(dt_util.utcnow())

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
        if old.state == new.state or new.context.id in self._own_contexts:
            return
        now = dt_util.utcnow()
        if self._requested is not None and self._requested[0] == new.state and now - self._requested[1] < OWN_WINDOW:
            return  # our own change, confirmed late by the device (the context was lost on the way)
        self.last_switch = LastSwitch(self._source_of(new.state), REASON_MANUAL, now)
        self._control_changed()
        if not self.control_enabled:
            return
        hours = float(settings.get(self.options, CONF_HOLD_HOURS) or 0)
        if hours <= 0:
            return
        self.hold_until = now + timedelta(hours=hours)
        self._log("manual_flip", self._source_of(new.state), now)
        self._control_changed()

    async def async_restore(
        self,
        enabled: bool,
        hold_until: datetime | None,
        source_since: tuple[str, datetime] | None,
        cop: tuple[str, CopSpan] | None = None,
    ) -> None:
        """What the Control switch kept from before a restart: a manual hold goes on, a run is not new,
        and the COP is still known (if it came from the same sensor)."""
        self.control_enabled = enabled
        now = dt_util.utcnow()
        self.hold_until = hold_until if enabled and hold_until is not None and hold_until > now else None
        if source_since is not None:
            self.source_since = source_since
        if cop is not None and cop[0] == self._opt(CONF_COP_HEATING_ENTITY):
            self.cop_history.restore(cop[1], now)
        await self.async_refresh()

    async def async_set_control(self, enabled: bool) -> None:
        self.control_enabled = enabled
        self.hold_until = None  # a fresh start
        await self.async_act()

    @property
    def prefer_pct(self) -> float:
        return self.numbers[NUM_PREFER]

    async def async_set_number(self, key: str, value: float) -> None:
        self.numbers[key] = float(value)
        await self.async_refresh()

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
            changed = False
            watches = []
            for watch, ok, delays, (on, off) in (
                (self.grid, self._grid_connected(), self._delays(CONF_GRID_LOST_MIN, CONF_GRID_BACK_MIN),
                 ("grid_lost", "grid_back")),
                (self.heat_pump_error, self._clear(CONF_HP_ERROR_ENTITIES),
                 self._delays(CONF_HP_ERROR_MIN, CONF_HP_OK_MIN), ("heat_pump_error", "heat_pump_ok")),
                (self.backup_heater, self._clear(CONF_BACKUP_HEATER_ENTITIES),
                 self._delays(CONF_BACKUP_HEATER_MIN, CONF_BACKUP_HEATER_GAS_MIN),
                 ("backup_heater", "backup_heater_done")),
            ):
                was = watch.active
                if watch.update(ok, now, *delays) != was:
                    self._log(on if watch.active else off, None, now)
                    changed = True
                watches.append((watch, delays))
            self._schedule_wakeup(watches, self._deadlines(now))
            decision = decide(
                enabled=self.control_enabled, mode=self.mode, planned=planned, current=current,
                failover=failover, hold_until=self.hold_until, now=now, grid_lost=self.grid.active,
                grid_overrides=bool(settings.get(self.options, CONF_GRID_OVERRIDES)),
                heat_pump_error=self.heat_pump_error.active, backup_heater=self.backup_heater.active,
                defrost=self._is_on(self._opt(CONF_DEFROST_ENTITY)),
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
                    reason = step.reason if decision.state == STATE_FOLLOWING and step else decision.state
                    self._log("switched", decision.target, now, reason)
                    self.last_switch = LastSwitch(decision.target, reason, now)
            if decision != self.decision or decision.target is not None or changed:
                self.decision = decision
                self._control_changed()

    def _grid_connected(self) -> bool | None:
        state = self.hass.states.get(self._opt(CONF_GRID_STATE_ENTITY) or "")
        if state is None or state.state in UNAVAILABLE:
            return None
        wanted = str(settings.get(self.options, CONF_GRID_CONNECTED_STATE) or "").strip().lower()
        return state.state.strip().lower() == wanted

    def _entities(self, key: str) -> list[str]:
        value = self.options.get(key) or []
        return [value] if isinstance(value, str) else list(value)

    def _clear(self, key: str) -> bool | None:
        """No problem reported by any of these sensors (None: none of them says anything)."""
        entities = self._entities(key)
        if not entities:
            return None
        states = [s.state if (s := self.hass.states.get(e)) else None for e in entities]
        problem = any_fault(states)
        return None if problem is None else not problem

    def _delays(self, on_key: str, off_key: str) -> tuple[timedelta, timedelta]:
        return (
            timedelta(minutes=float(settings.get(self.options, on_key))),
            timedelta(minutes=float(settings.get(self.options, off_key))),
        )

    @callback
    def _cancel_wakeup(self) -> None:
        if self._wakeup is not None:
            self._wakeup()
            self._wakeup = None

    def _deadlines(self, now: datetime) -> list[datetime]:
        """When a manual hold or the minimum run time of the running source ends."""
        found = []
        if self.hold_until is not None and self.hold_until > now:
            found.append(self.hold_until)
        cfg = self.data.settings if self.data else None
        current, since = self._current_source()
        if cfg is not None and current is not None and since is not None:
            end = since + (cfg.min_run_heat_pump if current == HEAT_PUMP else cfg.min_run_gas)
            if end > now:
                found.append(end)
        return found

    @callback
    def _schedule_wakeup(
        self, watches: list[tuple[Watch, tuple[timedelta, timedelta]]], others: list[datetime]
    ) -> None:
        """Wake up at the first moment the decision may change on its own: a delay, a hold or a
        minimum run time running out. Otherwise that waits for the next 15-minute tick."""
        self._cancel_wakeup()
        deadlines = [d for w, delays in watches if (d := w.next_deadline(*delays)) is not None] + others
        if deadlines:
            self._wakeup = async_track_point_in_utc_time(
                self.hass, self._due, min(deadlines) + timedelta(seconds=1)
            )

    @callback
    def _due(self, _now: datetime) -> None:
        self._wakeup = None
        self.hass.async_create_task(self.async_refresh())  # a new plan, then acting on it

    def _is_on(self, entity_id: str | None) -> bool:
        state = self.hass.states.get(entity_id or "")
        return state is not None and state.state == "on"

    @callback
    def _tick(self, _now: datetime) -> None:
        self.hass.async_create_task(self.async_refresh())

    @callback
    def _hourly(self, _now: datetime) -> None:
        self.config_entry.async_create_background_task(self.hass, self._refresh_weather(), f"{DOMAIN} weather")

    async def _refresh_weather(self) -> None:
        """The hourly temperature forecast changes about once an hour."""
        await self._fetch_weather()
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

    def _levels(self) -> tuple[float | None, bool, float | None, bool]:
        """Solar power (kW) and whether the sun shines enough; battery charge (%) and whether it is too low."""
        n = self.numbers
        solar_kw = self._power_kw(self._opt(CONF_SOLAR_POWER_ENTITY))
        sun = sunny(solar_kw, self._sunny, n[NUM_SUN_START], n[NUM_SUN_STOP])
        battery = self._number(self._opt(CONF_BATTERY_ENTITY))
        soc = battery[0] if battery else None
        low = battery_low(soc, self._current_source()[0] == HEAT_PUMP, n[NUM_BATTERY_START], n[NUM_BATTERY_STOP])
        return solar_kw, sun, soc, low

    def _cop_reading(self, key: str) -> float | None:
        reading = self._number(self._opt(key))
        return usable(reading[0]) if reading else None

    def _outdoor(self, now: datetime) -> tuple[float | None, float | None]:
        """The outdoor sensor, and the temperature to use now (the forecast if there is no sensor)."""
        reading = self._number(self._opt(CONF_OUTDOOR_ENTITY))
        sensor = reading[0] if reading else None
        return sensor, sensor if sensor is not None else temperature_at(self.weather_hourly, now)

    def _observe_cop(self, now: datetime) -> float | None:
        reading = self._cop_reading(CONF_COP_HEATING_ENTITY)
        self.cop_history.observe(reading, self._outdoor(now)[1], now)
        return reading

    def cop_to_keep(self) -> tuple[str, CopSpan] | None:
        """The measured COP and its sensor, for after a restart."""
        entity = self._opt(CONF_COP_HEATING_ENTITY)
        kept = self.cop_history.summary(settings.curve(self.options, CONF_COP_HEATING)) if entity else None
        return (entity, kept) if kept else None

    def _current_source(self) -> tuple[str | None, datetime | None]:
        state: State | None = self.hass.states.get(self._opt(CONF_SWITCH) or "")
        if state is None or state.state not in ("on", "off"):
            return None, None
        source = self._source_of(state.state)
        if self.source_since is None or self.source_since[0] != source:
            self.source_since = (source, state.last_changed)
        return self.source_since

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
        cfg = replace(settings.planner_settings(self.options, gas), prefer_heat_pump_pct=self.prefer_pct)
        current, since = self._current_source()

        # Sun and battery are measured now, never forecast: the plan's future intervals have neither.
        solar_kw, sun, soc, low = self._levels()
        self._sunny = sun
        outdoor_now, temp_now = self._outdoor(now)
        # The measured COP (its median while running) sets the level; the curve gives how it changes
        # with the temperature, and stands in until there is enough to go by.
        cop_live = self._observe_cop(now)
        cop = CopModel(cfg.cop_heating, self.cop_history.typical(cfg.cop_heating, temp_now), temp_now)

        intervals: list[Interval] = []
        for i, p in enumerate(points):
            if i == 0:
                intervals.append(Interval(
                    p.start, p.end, p.buy, p.sell, temp_now, sun,
                    cop.measured if cop.measured is not None else cop.at(temp_now), low,
                ))
            else:
                temp = temperature_at(self.weather_hourly, p.start)
                if temp is None:
                    temp = outdoor_now
                intervals.append(Interval(
                    p.start, p.end, p.buy, p.sell, temp, False,
                    cop.at(temp),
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
            sun=sun,
            battery_low=low,
            settings=cfg,
            missing=missing,
            inputs={
                "solar_kw": solar_kw,
                "sun": sun,
                "battery_pct": soc,
                "battery_low": low,
                "outdoor_temperature": outdoor_now,
                "temperature_used_now": temp_now,
                "cop_heating_live": cop_live,
                "cop_heating_measured": cop.measured,
                "cop_heating_measured_minutes": round(self.cop_history.duration.total_seconds() / 60),
                "cop_heating_scale": round(cop.scale, 3),
                "weather_hours": len(self.weather_hourly),
                "price_intervals": len(points),
            },
        )
