"""Which heat source is cheaper, now and in each coming interval. Plain Python.

The cost of one kWh of heat:

* heat pump: electricity price / COP (the COP depends on the outdoor temperature);
* gas boiler: gas price / boiler efficiency (on the same basis as the gas price).

The electricity price is the **sell** price for the part of the heat pump's power that
the surplus (energy that would go to the grid) covers, and the **buy** price for the rest.

The plan walks the intervals in order and keeps the source it has unless the other one
is cheaper by more than a margin **and** the current source has run its minimum time.
That way the plan shows what will really happen and does not flap.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from .const import GAS_BOILER, HEAT_PUMP
from .cop import CopCurve

# Why a row has the source it has.
REASON_CHEAPER = "cheaper"  # the cheaper source at the buy price
REASON_SURPLUS = "solar_surplus"  # the heat pump wins only thanks to the surplus
REASON_MARGIN = "margin"  # the other source is cheaper, but not by enough to switch
REASON_MIN_RUN = "min_run_time"  # the other source is cheaper, but this one has not run long enough
REASON_NO_DATA = "no_data"  # a price or the temperature is missing: keep what runs
REASONS = (REASON_CHEAPER, REASON_SURPLUS, REASON_MARGIN, REASON_MIN_RUN, REASON_NO_DATA)

RUNNING_KW = 0.3  # above this the heat pump counts as running


@dataclass(frozen=True, slots=True)
class Settings:
    gas_price: float  # per kWh, same basis as the efficiencies
    efficiency_heating: float  # 0..1.2
    efficiency_dhw: float
    cop_heating: CopCurve
    cop_dhw: CopCurve
    min_run_heat_pump: timedelta
    min_run_gas: timedelta
    margin_pct: float  # e.g. 10 for 10 %
    margin_abs: float  # per kWh of heat


@dataclass(frozen=True, slots=True)
class Interval:
    start: datetime
    end: datetime
    buy: float | None
    sell: float | None
    temperature: float | None  # outdoor °C
    surplus_kw: float  # power that would go to the grid, available to the heat pump
    heat_pump_kw: float  # the heat pump's electrical power while it runs


@dataclass(frozen=True, slots=True)
class Costs:
    share: float  # part of the heat pump's power covered by the surplus, 0..1
    electricity: float  # price per kWh used for the heat pump
    cop: float
    cop_dhw: float
    heat_pump: float  # per kWh of heat, space heating
    gas_boiler: float
    heat_pump_dhw: float
    gas_boiler_dhw: float

    @property
    def cheaper(self) -> str:
        return HEAT_PUMP if self.heat_pump < self.gas_boiler else GAS_BOILER

    @property
    def cheaper_dhw(self) -> str:
        return HEAT_PUMP if self.heat_pump_dhw < self.gas_boiler_dhw else GAS_BOILER

    @property
    def break_even_cop(self) -> float | None:
        """The COP at which both cost the same (None when gas costs nothing)."""
        return self.electricity / self.gas_boiler if self.gas_boiler > 0 else None

    @property
    def break_even_price(self) -> float:
        """The electricity price at which both cost the same, at this COP."""
        return self.gas_boiler * self.cop


@dataclass(frozen=True, slots=True)
class Step:
    interval: Interval
    costs: Costs | None
    source: str | None
    reason: str


def surplus_share(surplus_kw: float, heat_pump_kw: float) -> float:
    if heat_pump_kw <= 0:
        return 0.0
    return min(max(surplus_kw, 0.0) / heat_pump_kw, 1.0)


def costs(interval: Interval, settings: Settings) -> Costs | None:
    """What a kWh of heat costs from each source in this interval, or None without data."""
    if interval.buy is None or interval.temperature is None:
        return None
    sell = interval.sell if interval.sell is not None else 0.0
    share = surplus_share(interval.surplus_kw, interval.heat_pump_kw)
    electricity = share * sell + (1 - share) * interval.buy
    cop = settings.cop_heating.at(interval.temperature)
    cop_dhw = settings.cop_dhw.at(interval.temperature)
    return Costs(
        share=share,
        electricity=electricity,
        cop=cop,
        cop_dhw=cop_dhw,
        heat_pump=electricity / cop,
        gas_boiler=settings.gas_price / settings.efficiency_heating,
        heat_pump_dhw=electricity / cop_dhw,
        gas_boiler_dhw=settings.gas_price / settings.efficiency_dhw,
    )


def _cost_of(c: Costs, source: str) -> float:
    return c.heat_pump if source == HEAT_PUMP else c.gas_boiler


def beats(candidate: float, current: float, margin_pct: float, margin_abs: float) -> bool:
    """Whether a cost is lower than the current one by more than the margin."""
    gap = current - candidate
    if gap < margin_abs or gap <= 0:
        return False
    return current <= 0 or gap >= current * margin_pct / 100


def plan(
    intervals: Sequence[Interval],
    settings: Settings,
    current: str | None,
    since: datetime | None,
    now: datetime,
) -> list[Step]:
    """The source for each interval, from the one that runs now (``current``, since ``since``)."""
    steps: list[Step] = []
    for interval in intervals:
        at = max(interval.start, now)
        c = costs(interval, settings)
        if c is None:
            steps.append(Step(interval, None, current, REASON_NO_DATA))
            continue
        cheaper = c.cheaper
        if current is None or cheaper == current:
            if current is None:
                since = at
            current = cheaper
            steps.append(Step(interval, c, current, _reason(c, interval, current)))
            continue
        if not beats(_cost_of(c, cheaper), _cost_of(c, current), settings.margin_pct, settings.margin_abs):
            steps.append(Step(interval, c, current, REASON_MARGIN))
            continue
        min_run = settings.min_run_heat_pump if current == HEAT_PUMP else settings.min_run_gas
        if since is not None and at - since < min_run:
            steps.append(Step(interval, c, current, REASON_MIN_RUN))
            continue
        current, since = cheaper, at
        steps.append(Step(interval, c, current, _reason(c, interval, current)))
    return steps


def _reason(c: Costs, interval: Interval, source: str) -> str:
    """Cheaper at the buy price, or the heat pump wins only thanks to the surplus."""
    if source == HEAT_PUMP and c.share > 0 and interval.buy is not None and interval.buy / c.cop >= c.gas_boiler:
        return REASON_SURPLUS
    return REASON_CHEAPER


def next_change(steps: Sequence[Step], current: str | None) -> Step | None:
    """The first planned step whose source differs from the one running now."""
    for step in steps:
        if step.source is not None and step.source != current:
            return step
    return None


def fill_battery(excess_kwh: Sequence[float], room_kwh: float) -> list[float]:
    """What reaches the grid when the battery takes the excess first, until it is full."""
    out = []
    for kwh in excess_kwh:
        take = min(max(kwh, 0.0), max(room_kwh, 0.0))
        room_kwh -= take
        out.append(max(kwh, 0.0) - take)
    return out
