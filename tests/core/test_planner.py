"""The decision engine: cost of heat, margin, minimum run times, the sun rule."""

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.heat_source_planner.const import GAS_BOILER, HEAT_PUMP
from custom_components.heat_source_planner.cop import parse_curve
from custom_components.heat_source_planner.planner import (
    REASON_BATTERY,
    REASON_CHEAPER,
    REASON_MARGIN,
    REASON_MIN_RUN,
    REASON_NO_DATA,
    REASON_PREFERRED,
    REASON_SUN,
    Interval,
    Settings,
    battery_low,
    beats,
    costs,
    next_change,
    plan,
    sunny,
)

T0 = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
FLAT_COP = parse_curve("0: 3.0")  # COP 3 at any temperature


def settings(**kw) -> Settings:
    base = dict(
        gas_price=0.317,
        efficiency_heating=0.95,
        cop_heating=FLAT_COP,
        min_run_heat_pump=timedelta(minutes=30),
        min_run_gas=timedelta(minutes=15),
        margin_pct=10.0,
        margin_abs=0.02,
    )
    return Settings(**(base | kw))


def iv(i: int, buy=1.3138, sell=0.9, temp=5.0, sun=False, cop=None, low=False) -> Interval:
    start = T0 + timedelta(minutes=15 * i)
    return Interval(start, start + timedelta(minutes=15), buy, sell, temp, sun, cop, low)


def test_cost_of_heat_from_each_source():
    c = costs(iv(0), settings())
    assert c.electricity == pytest.approx(1.3138)
    assert c.heat_pump == pytest.approx(1.3138 / 3.0)
    assert c.gas_boiler == pytest.approx(0.317 / 0.95)
    assert c.cheaper == GAS_BOILER  # 0.438 against 0.334
    assert c.break_even_cop == pytest.approx(1.3138 / (0.317 / 0.95))
    assert c.break_even_price == pytest.approx(0.317 / 0.95 * 3.0)


def test_how_much_cheaper_in_percent_of_the_dearer_source():
    c = costs(iv(0, buy=1.49, temp=5.0), settings(cop_heating=parse_curve("0: 3.1")))
    assert c.cheaper == GAS_BOILER
    assert c.cheaper_by == pytest.approx((1.49 / 3.1 - 0.317 / 0.95) / (1.49 / 3.1) * 100)  # about 31 %
    free = costs(iv(0, buy=0.0), settings())
    assert free.cheaper == HEAT_PUMP and free.cheaper_by == pytest.approx(100.0)
    assert costs(iv(0, temp=None), settings()).cheaper_by is None


def test_without_a_cop_or_a_price_only_the_gas_side_is_known():
    for c in (costs(iv(0, temp=None), settings()), costs(iv(0, buy=None), settings())):
        assert c.gas_boiler == pytest.approx(0.317 / 0.95)
        assert c.heat_pump is None and c.cheaper is None
    no_cop = costs(iv(0, temp=None), settings())
    assert no_cop.break_even_cop == pytest.approx(1.3138 / (0.317 / 0.95))  # needs only the prices
    assert no_cop.break_even_price is None
    assert costs(iv(0, buy=None), settings()).break_even_cop is None


def test_a_known_cop_beats_the_curve_and_needs_no_temperature():
    start = T0
    known = Interval(start, start + timedelta(minutes=15), 1.3138, 0.9, None, cop=4.0)
    c = costs(known, settings())
    assert c.cop == 4.0 and c.heat_pump == pytest.approx(1.3138 / 4.0)


def test_margin_needs_both_the_share_and_the_amount():
    assert beats(0.80, 1.00, 10, 0.02)  # 20 % and 0.20 cheaper
    assert not beats(0.95, 1.00, 10, 0.02)  # only 5 %
    assert not beats(0.09, 0.10, 5, 0.02)  # 10 %, but only 0.01
    assert not beats(1.0, 1.0, 0, 0)  # equal is not cheaper
    assert beats(-0.1, 0.0, 10, 0.02)  # from a free source, the amount decides


def test_plan_starts_with_the_cheaper_source_when_nothing_runs():
    steps = plan([iv(0)], settings(), None, None, T0)
    assert steps[0].source == GAS_BOILER and steps[0].reason == REASON_CHEAPER


def test_plan_keeps_the_running_source_inside_the_margin():
    # Heat pump at 0.95/3 = 0.317 against gas 0.334: cheaper, but by 5 % only.
    steps = plan([iv(0, buy=0.95)], settings(), GAS_BOILER, T0 - timedelta(hours=2), T0)
    assert steps[0].source == GAS_BOILER and steps[0].reason == REASON_MARGIN


def test_plan_switches_when_clearly_cheaper_and_the_minimum_time_has_passed():
    steps = plan([iv(0, buy=0.6)], settings(), GAS_BOILER, T0 - timedelta(hours=2), T0)
    assert steps[0].source == HEAT_PUMP and steps[0].reason == REASON_CHEAPER


def test_minimum_run_time_holds_the_current_source():
    cheap_hp = [iv(i, buy=0.6) for i in range(4)]
    # Gas started 5 minutes ago and must run 15: the first interval keeps gas.
    steps = plan(cheap_hp, settings(), GAS_BOILER, T0 - timedelta(minutes=5), T0)
    assert [s.source for s in steps] == [GAS_BOILER, HEAT_PUMP, HEAT_PUMP, HEAT_PUMP]
    assert steps[0].reason == REASON_MIN_RUN


def test_plan_does_not_flap_back_before_the_heat_pump_has_run_its_time():
    prices = [0.6, 1.3138, 1.3138, 1.3138]  # cheap once, then dear again
    steps = plan([iv(i, buy=b) for i, b in enumerate(prices)], settings(), GAS_BOILER, T0 - timedelta(hours=1), T0)
    # Heat pump from interval 0; it must run 30 minutes, so gas returns at interval 2.
    assert [s.source for s in steps] == [HEAT_PUMP, HEAT_PUMP, GAS_BOILER, GAS_BOILER]
    assert steps[1].reason == REASON_MIN_RUN


def test_sun_runs_the_heat_pump_whatever_the_cost():
    for cop in (3.6, 2.2):  # greedy: even when gas is much cheaper
        steps = plan([iv(0, sun=True, cop=cop)], settings(), GAS_BOILER, T0 - timedelta(hours=1), T0)
        assert steps[0].source == HEAT_PUMP and steps[0].reason == REASON_SUN


def test_sun_runs_the_heat_pump_even_without_a_cop():
    steps = plan([iv(0, sun=True, temp=None)], settings(), GAS_BOILER, T0 - timedelta(hours=1), T0)
    assert steps[0].source == HEAT_PUMP and steps[0].reason == REASON_SUN


def test_a_good_cop_without_sun_stays_on_gas():
    steps = plan([iv(0, cop=3.6)], settings(), GAS_BOILER, T0 - timedelta(hours=1), T0)
    assert steps[0].source == GAS_BOILER


def test_prefer_the_heat_pump_up_to_a_percentage_dearer():
    # COP 3.5 at 1.3138: 0.375 against gas 0.334, 12.4 % dearer.
    for pct, source in ((0, GAS_BOILER), (10, GAS_BOILER), (15, HEAT_PUMP)):
        steps = plan([iv(0, cop=3.5)], settings(prefer_heat_pump_pct=pct), None, None, T0)
        assert steps[0].source == source, pct
    assert steps[0].reason == REASON_PREFERRED
    # From gas the margin still applies, to the weighed cost: 0.375 / 1.3 = 0.289, 13 % under gas.
    steps = plan([iv(0, cop=3.5)], settings(prefer_heat_pump_pct=30), GAS_BOILER, T0 - timedelta(hours=1), T0)
    assert steps[0].source == HEAT_PUMP
    steps = plan([iv(0, cop=3.5)], settings(prefer_heat_pump_pct=20), GAS_BOILER, T0 - timedelta(hours=1), T0)
    assert steps[0].source == GAS_BOILER and steps[0].reason == REASON_MARGIN  # 0.3125: only 6 % under
    # Back to gas once the heat pump is dearer than the preference allows.
    steps = plan([iv(0, cop=3.0)], settings(prefer_heat_pump_pct=15), HEAT_PUMP, T0 - timedelta(hours=1), T0)
    assert steps[0].source == GAS_BOILER  # 0.438: 31 % dearer
    # The costs themselves stay honest: gas is still the cheaper one.
    assert steps[0].costs.cheaper == GAS_BOILER


def test_the_sun_starts_at_the_start_level_and_ends_below_the_stop_level():
    assert not sunny(1.9, False, 2.0, 1.5) and sunny(2.0, False, 2.0, 1.5)
    assert sunny(1.5, True, 2.0, 1.5) and not sunny(1.4, True, 2.0, 1.5)
    assert not sunny(None, True, 2.0, 1.5)
    assert sunny(2.5, True, 2.0, 3.0) and not sunny(1.9, True, 2.0, 3.0)  # a stop above the start counts as the start


def test_the_battery_blocks_a_start_below_one_level_and_stops_a_run_below_another():
    assert battery_low(49, False, 50, 30) and not battery_low(50, False, 50, 30)
    assert not battery_low(30, True, 50, 30) and battery_low(29, True, 50, 30)
    assert not battery_low(None, True, 50, 30)  # an unknown level does not count
    assert not battery_low(40, True, 30, 50) and battery_low(29, True, 30, 50)  # a stop above the start: the start


def test_a_low_battery_turns_the_sun_rule_off_but_not_the_price():
    ago = T0 - timedelta(hours=1)
    # Gas is cheaper: only the sun would run the heat pump, and the battery needs it first.
    for current in (None, GAS_BOILER, HEAT_PUMP):
        steps = plan([iv(0, sun=True, low=True)], settings(), current, ago, T0)
        assert (steps[0].source, steps[0].reason) == (GAS_BOILER, REASON_BATTERY), current
    # The heat pump is cheaper at the buy price: it runs from the grid, with or without sun.
    for sun in (True, False):
        for current in (None, GAS_BOILER, HEAT_PUMP):
            steps = plan([iv(0, buy=0.6, sun=sun, low=True)], settings(), current, ago, T0)
            assert (steps[0].source, steps[0].reason) == (HEAT_PUMP, REASON_CHEAPER), (sun, current)
    # The user's preference counts as well: 0.375 against gas 0.334.
    steps = plan([iv(0, cop=3.5, low=True)], settings(prefer_heat_pump_pct=15), HEAT_PUMP, ago, T0)
    assert (steps[0].source, steps[0].reason) == (HEAT_PUMP, REASON_PREFERRED)


def test_a_low_battery_waits_for_the_minimum_run_time_and_a_full_one_decides_nothing():
    steps = plan([iv(0, sun=True, low=True)], settings(), HEAT_PUMP, T0 - timedelta(minutes=5), T0)
    assert (steps[0].source, steps[0].reason) == (HEAT_PUMP, REASON_MIN_RUN)
    # Not low, but no sun: the energy in it may come from the grid, so the price decides.
    steps = plan([iv(0)], settings(), HEAT_PUMP, T0 - timedelta(hours=1), T0)
    assert (steps[0].source, steps[0].reason) == (GAS_BOILER, REASON_CHEAPER)


def test_the_sun_ignores_the_margin_but_not_the_minimum_run_time():
    # Heat pump a little cheaper (inside the margin): the sun switches anyway.
    steps = plan([iv(0, buy=0.95, sun=True, cop=3.6)], settings(), GAS_BOILER, T0 - timedelta(hours=1), T0)
    assert steps[0].source == HEAT_PUMP and steps[0].reason == REASON_CHEAPER
    # Gas started 5 minutes ago: it runs its 15 minutes first.
    rows = [iv(0, sun=True, cop=3.6), iv(1, sun=True, cop=3.6)]
    steps = plan(rows, settings(), GAS_BOILER, T0 - timedelta(minutes=5), T0)
    assert [(s.source, s.reason) for s in steps] == [(GAS_BOILER, REASON_MIN_RUN), (HEAT_PUMP, REASON_SUN)]


def test_when_the_sun_goes_gas_returns_after_the_heat_pumps_minimum_run():
    rows = [iv(0, sun=True, cop=3.6), iv(1, cop=3.6), iv(2, cop=3.6)]
    steps = plan(rows, settings(), GAS_BOILER, T0 - timedelta(hours=1), T0)
    assert [s.source for s in steps] == [HEAT_PUMP, HEAT_PUMP, GAS_BOILER]
    assert steps[1].reason == REASON_MIN_RUN


def test_rows_without_data_keep_the_running_source():
    steps = plan([iv(0, temp=None), iv(1)], settings(), HEAT_PUMP, T0 - timedelta(hours=1), T0)
    assert steps[0].source == HEAT_PUMP and steps[0].reason == REASON_NO_DATA
    assert steps[0].costs.heat_pump is None and steps[0].costs.gas_boiler > 0


def test_next_change_finds_the_first_other_source():
    steps = plan([iv(0, buy=0.6), iv(1, buy=0.6)], settings(min_run_gas=timedelta(minutes=20)),
                 GAS_BOILER, T0 - timedelta(minutes=10), T0)
    change = next_change(steps, GAS_BOILER)
    assert change is steps[1]
    assert next_change(steps, HEAT_PUMP) is steps[0]
