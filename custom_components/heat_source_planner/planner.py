"""Which heat source is cheaper, now and in each coming interval. Plain Python.

The cost of one kWh of heat:

* heat pump: electricity price / COP (from the outdoor temperature, or measured);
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
from datetime import date, datetime, timedelta

from .const import GAS_BOILER, HEAT_PUMP
from .cop import CopCurve

# Why a row has the source it has.
REASON_CHEAPER = "cheaper"  # the cheaper source at the buy price
REASON_SURPLUS = "solar_surplus"  # the heat pump wins only thanks to the surplus
REASON_MARGIN = "margin"  # the other source is cheaper, but not by enough to switch
REASON_MIN_RUN = "min_run_time"  # the other source is cheaper, but this one has not run long enough
REASON_NO_DATA = "no_data"  # no buy price, or no COP (no temperature, no measured COP): keep what runs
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
    cop: float | None = None  # when known (measured or fitted); otherwise from the curve and the temperature
    cop_dhw: float | None = None


@dataclass(frozen=True, slots=True)
class Costs:
    """The gas side is always known; the heat pump side needs a buy price and a COP."""

    share: float  # part of the heat pump's power covered by the surplus, 0..1
    electricity: float | None  # price per kWh used for the heat pump
    cop: float | None
    cop_dhw: float | None
    heat_pump: float | None  # per kWh of heat, space heating
    gas_boiler: float
    heat_pump_dhw: float | None
    gas_boiler_dhw: float

    @property
    def cheaper(self) -> str | None:
        if self.heat_pump is None:
            return None
        return HEAT_PUMP if self.heat_pump < self.gas_boiler else GAS_BOILER

    @property
    def cheaper_dhw(self) -> str | None:
        if self.heat_pump_dhw is None:
            return None
        return HEAT_PUMP if self.heat_pump_dhw < self.gas_boiler_dhw else GAS_BOILER

    @property
    def cheaper_by(self) -> float | None:
        """How much cheaper the cheaper source is, in % of the dearer one (100 = free)."""
        return _cheaper_by(self.heat_pump, self.gas_boiler)

    @property
    def cheaper_by_dhw(self) -> float | None:
        return _cheaper_by(self.heat_pump_dhw, self.gas_boiler_dhw)

    @property
    def break_even_cop(self) -> float | None:
        """The COP at which both cost the same (needs no COP, only the prices)."""
        if self.electricity is None or self.gas_boiler <= 0:
            return None
        return self.electricity / self.gas_boiler

    @property
    def break_even_price(self) -> float | None:
        """The electricity price at which both cost the same, at this COP."""
        return self.gas_boiler * self.cop if self.cop is not None else None


def _cheaper_by(heat_pump: float | None, gas: float) -> float | None:
    if heat_pump is None:
        return None
    dearer, cheaper = max(heat_pump, gas), min(heat_pump, gas)
    return (dearer - cheaper) / dearer * 100 if dearer > 0 else None


@dataclass(frozen=True, slots=True)
class Step:
    interval: Interval
    costs: Costs
    source: str | None
    reason: str


def surplus_share(surplus_kw: float, heat_pump_kw: float) -> float:
    if heat_pump_kw <= 0:
        return 0.0
    return min(max(surplus_kw, 0.0) / heat_pump_kw, 1.0)


def _cop(known: float | None, curve: CopCurve, temperature: float | None) -> float | None:
    if known is not None:
        return known
    return curve.at(temperature) if temperature is not None else None


def costs(interval: Interval, settings: Settings) -> Costs:
    """What a kWh of heat costs from each source in this interval (heat pump: None without data)."""
    sell = interval.sell if interval.sell is not None else 0.0
    share = surplus_share(interval.surplus_kw, interval.heat_pump_kw)
    electricity = share * sell + (1 - share) * interval.buy if interval.buy is not None else None
    cop = _cop(interval.cop, settings.cop_heating, interval.temperature)
    cop_dhw = _cop(interval.cop_dhw, settings.cop_dhw, interval.temperature)
    return Costs(
        share=share,
        electricity=electricity,
        cop=cop,
        cop_dhw=cop_dhw,
        heat_pump=electricity / cop if electricity is not None and cop else None,
        gas_boiler=settings.gas_price / settings.efficiency_heating,
        heat_pump_dhw=electricity / cop_dhw if electricity is not None and cop_dhw else None,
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
        cheaper = c.cheaper
        if cheaper is None:
            steps.append(Step(interval, c, current, REASON_NO_DATA))
            continue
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
    if source != HEAT_PUMP or c.share <= 0 or not c.cop or interval.buy is None:
        return REASON_CHEAPER
    if interval.buy / c.cop >= c.gas_boiler:
        return REASON_SURPLUS
    return REASON_CHEAPER


def next_change(steps: Sequence[Step], current: str | None) -> Step | None:
    """The first planned step whose source differs from the one running now."""
    for step in steps:
        if step.source is not None and step.source != current:
            return step
    return None


def solar_surplus(
    net_kwh: Sequence[float],
    days: Sequence[date],
    capacity_kwh: float | None = None,
    start_kwh: float = 0.0,
    reserve_kwh: float = 0.0,
) -> tuple[list[float], set[date]]:
    """Sun the heat pump can use at the sell price, per interval (kWh), and the days the battery fills.

    ``net_kwh`` is the expected solar minus the house's load without the heat pump. Without a
    battery every positive net counts. With one, the battery is followed through the intervals
    (charged by the excess, emptied by the deficit down to the reserve). On a day it fills
    anyway, all the excess counts: sun the heat pump takes would otherwise only be exported
    later that day. On a day it does not fill, the excess saves buying tonight, so it does not.
    """
    if not capacity_kwh:
        return [max(n, 0.0) for n in net_kwh], set(days)
    energy = min(max(start_kwh, 0.0), capacity_kwh)
    full_days: set[date] = set()
    overflow = []
    for net, day in zip(net_kwh, days):
        if net > 0:
            charge = min(net, capacity_kwh - energy)
            energy += charge
            overflow.append(net - charge)
            if energy >= capacity_kwh - 1e-6:
                full_days.add(day)
        else:
            energy = max(energy + net, min(reserve_kwh, energy))
            overflow.append(0.0)
    out = [max(n, 0.0) if d in full_days else o for n, d, o in zip(net_kwh, days, overflow)]
    return out, full_days
