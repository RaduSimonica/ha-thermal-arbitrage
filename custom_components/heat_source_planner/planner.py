"""Which heat source to use, now and in each coming interval. Plain Python.

The cost of one kWh of heat:

* heat pump: buy price / COP (from the outdoor temperature, or measured);
* gas boiler: gas price / boiler efficiency (on the same basis as the gas price).

Two rules:

1. **Sun:** while the sun shines (solar power above a threshold, measured now) the heat pump runs,
   whatever the cost: greedy, to burn as little gas as possible. Sun is not forecast: future
   intervals have none.
2. **Cheaper:** otherwise the cheaper source at the buy price (the heat pump in cheap hours on a
   dynamic tariff, gas otherwise). The user may prefer the heat pump up to a percentage dearer
   than gas: it then counts as cheaper while its cost is within that percentage. The plan walks the intervals in order and keeps the source it has unless the
other one wins **and** the current source has run its minimum time. Going to the heat pump by
price also needs it to be cheaper by a margin; gas comes back as soon as it is cheaper. That way
the plan shows what will really happen and does not flap.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from .const import GAS_BOILER, HEAT_PUMP
from .cop import CopCurve

# Why a row has the source it has.
REASON_CHEAPER = "cheaper"  # the cheaper source at the buy price
REASON_SUN = "sun"  # gas is cheaper, but the sun shines
REASON_PREFERRED = "preferred"  # gas is cheaper, but the heat pump is within the preferred percentage
REASON_MARGIN = "margin"  # the heat pump is cheaper, but not by enough to leave gas
REASON_MIN_RUN = "min_run_time"  # the other source wins, but this one has not run long enough
REASON_NO_DATA = "no_data"  # no buy price, or no COP (no temperature, no measured COP): keep what runs
REASONS = (REASON_CHEAPER, REASON_SUN, REASON_PREFERRED, REASON_MARGIN, REASON_MIN_RUN, REASON_NO_DATA)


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
    prefer_heat_pump_pct: float = 0.0  # the heat pump counts as cheaper up to this % dearer than gas


@dataclass(frozen=True, slots=True)
class Interval:
    start: datetime
    end: datetime
    buy: float | None
    sell: float | None
    temperature: float | None  # outdoor °C
    sun: bool = False  # the sun shines enough (measured now; never in the future)
    cop: float | None = None  # when known (measured or fitted); otherwise from the curve and the temperature
    cop_dhw: float | None = None


@dataclass(frozen=True, slots=True)
class Costs:
    """The gas side is always known; the heat pump side needs a buy price and a COP."""

    electricity: float | None  # the buy price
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
        """How much cheaper the cheaper source is, in % of the dearer one."""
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


def _cop(known: float | None, curve: CopCurve, temperature: float | None) -> float | None:
    if known is not None:
        return known
    return curve.at(temperature) if temperature is not None else None


def costs(interval: Interval, settings: Settings) -> Costs:
    """What a kWh of heat costs from each source in this interval (heat pump: None without data)."""
    buy = interval.buy
    cop = _cop(interval.cop, settings.cop_heating, interval.temperature)
    cop_dhw = _cop(interval.cop_dhw, settings.cop_dhw, interval.temperature)
    return Costs(
        electricity=buy,
        cop=cop,
        cop_dhw=cop_dhw,
        heat_pump=buy / cop if buy is not None and cop else None,
        gas_boiler=settings.gas_price / settings.efficiency_heating,
        heat_pump_dhw=buy / cop_dhw if buy is not None and cop_dhw else None,
        gas_boiler_dhw=settings.gas_price / settings.efficiency_dhw,
    )


def _weighed(c: Costs, source: str, settings: Settings) -> float:
    """The cost the plan compares: the heat pump's divided by (1 + the preferred percentage)."""
    if source == GAS_BOILER:
        return c.gas_boiler
    return c.heat_pump / (1 + max(settings.prefer_heat_pump_pct, 0.0) / 100)


def _wanted(c: Costs, settings: Settings) -> str | None:
    if c.heat_pump is None:
        return None
    return HEAT_PUMP if _weighed(c, HEAT_PUMP, settings) < c.gas_boiler else GAS_BOILER


def beats(candidate: float, current: float, margin_pct: float, margin_abs: float) -> bool:
    """Whether a cost is lower than the current one by more than the margin."""
    gap = current - candidate
    if gap < margin_abs or gap <= 0:
        return False
    return current <= 0 or gap >= current * margin_pct / 100


SUN_STOP_RATIO = 0.75  # once on sun, it ends only below this part of the threshold (a cloud does not flap it)


def sunny(solar_kw: float | None, was_sunny: bool, threshold_kw: float) -> bool:
    """Whether the sun shines enough now: from the threshold on, and until it falls below 75 % of it."""
    if solar_kw is None:
        return False
    return solar_kw >= threshold_kw * (SUN_STOP_RATIO if was_sunny else 1.0)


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
        wanted = _wanted(c, settings)
        sun = interval.sun
        if wanted is None and not sun:
            steps.append(Step(interval, c, current, REASON_NO_DATA))
            continue
        if sun and wanted != HEAT_PUMP:
            reason = REASON_SUN
        elif wanted == HEAT_PUMP and c.cheaper == GAS_BOILER:
            reason = REASON_PREFERRED
        else:
            reason = REASON_CHEAPER
        if sun:
            wanted = HEAT_PUMP
        if current is None or wanted == current:
            if current is None:
                since = at
            current = wanted
            steps.append(Step(interval, c, current, reason))
            continue
        # The margin applies only to going to the heat pump by price: gas is the default and comes back as
        # soon as it is cheaper (the band between keeps it from flapping), also when the sun goes.
        margin = wanted == HEAT_PUMP and not sun
        if margin and not beats(
            _weighed(c, wanted, settings), _weighed(c, current, settings), settings.margin_pct, settings.margin_abs
        ):
            steps.append(Step(interval, c, current, REASON_MARGIN))
            continue
        min_run = settings.min_run_heat_pump if current == HEAT_PUMP else settings.min_run_gas
        if since is not None and at - since < min_run:
            steps.append(Step(interval, c, current, REASON_MIN_RUN))
            continue
        current, since = wanted, at
        steps.append(Step(interval, c, current, reason))
    return steps


def next_change(steps: Sequence[Step], current: str | None) -> Step | None:
    """The first planned step whose source differs from the one running now."""
    for step in steps:
        if step.source is not None and step.source != current:
            return step
    return None
