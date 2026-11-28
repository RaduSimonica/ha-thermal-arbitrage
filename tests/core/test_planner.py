"""The decision engine: cost of heat, margin, minimum run times, surplus."""

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.heat_source_planner.const import GAS_BOILER, HEAT_PUMP
from custom_components.heat_source_planner.cop import parse_curve
from custom_components.heat_source_planner.planner import (
    REASON_CHEAPER,
    REASON_MARGIN,
    REASON_MIN_RUN,
    REASON_NO_DATA,
    REASON_SURPLUS,
    Interval,
    Settings,
    beats,
    costs,
    next_change,
    plan,
    solar_surplus,
    surplus_share,
)

T0 = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
FLAT_COP = parse_curve("0: 3.0")  # COP 3 at any temperature


def settings(**kw) -> Settings:
    base = dict(
        gas_price=0.317,
        efficiency_heating=0.95,
        efficiency_dhw=0.85,
        cop_heating=FLAT_COP,
        cop_dhw=parse_curve("0: 2.5"),
        min_run_heat_pump=timedelta(minutes=30),
        min_run_gas=timedelta(minutes=15),
        margin_pct=10.0,
        margin_abs=0.02,
    )
    return Settings(**(base | kw))


def iv(i: int, buy=1.3138, sell=0.9, temp=5.0, surplus=0.0, hp_kw=1.5) -> Interval:
    start = T0 + timedelta(minutes=15 * i)
    return Interval(start, start + timedelta(minutes=15), buy, sell, temp, surplus, hp_kw)


def test_cost_of_heat_from_each_source():
    c = costs(iv(0), settings())
    assert c.electricity == pytest.approx(1.3138)
    assert c.heat_pump == pytest.approx(1.3138 / 3.0)
    assert c.gas_boiler == pytest.approx(0.317 / 0.95)
    assert c.heat_pump_dhw == pytest.approx(1.3138 / 2.5)
    assert c.gas_boiler_dhw == pytest.approx(0.317 / 0.85)
    assert c.cheaper == GAS_BOILER  # 0.438 against 0.334
    assert c.break_even_cop == pytest.approx(1.3138 / (0.317 / 0.95))
    assert c.break_even_price == pytest.approx(0.317 / 0.95 * 3.0)


def test_how_much_cheaper_in_percent_of_the_dearer_source():
    c = costs(iv(0, buy=1.49, temp=5.0), settings(cop_heating=parse_curve("0: 3.1")))
    assert c.cheaper == GAS_BOILER
    assert c.cheaper_by == pytest.approx((1.49 / 3.1 - 0.317 / 0.95) / (1.49 / 3.1) * 100)  # about 31 %
    free = costs(iv(0, buy=1.49, sell=0.0, surplus=5.0), settings())
    assert free.cheaper == HEAT_PUMP and free.cheaper_by == pytest.approx(100.0)  # runs on wasted sun
    assert costs(iv(0, temp=None), settings()).cheaper_by is None
    dhw = costs(iv(0, buy=0.5), settings())
    assert dhw.cheaper_dhw == HEAT_PUMP
    assert dhw.cheaper_by_dhw == pytest.approx((0.317 / 0.85 - 0.5 / 2.5) / (0.317 / 0.85) * 100)


def test_surplus_prices_the_covered_part_at_the_sell_price():
    assert surplus_share(0.75, 1.5) == 0.5
    assert surplus_share(5, 1.5) == 1.0
    assert surplus_share(-1, 1.5) == 0.0
    c = costs(iv(0, buy=1.5, sell=0.5, surplus=0.75), settings())
    assert c.electricity == pytest.approx(1.0)  # half at 0.5, half at 1.5


def test_without_a_cop_or_a_price_only_the_gas_side_is_known():
    for c in (costs(iv(0, temp=None), settings()), costs(iv(0, buy=None), settings())):
        assert c.gas_boiler == pytest.approx(0.317 / 0.95)
        assert c.gas_boiler_dhw == pytest.approx(0.317 / 0.85)
        assert c.heat_pump is None and c.heat_pump_dhw is None and c.cheaper is None
    no_cop = costs(iv(0, temp=None), settings())
    assert no_cop.break_even_cop == pytest.approx(1.3138 / (0.317 / 0.95))  # needs only the prices
    assert no_cop.break_even_price is None
    assert costs(iv(0, buy=None), settings()).break_even_cop is None


def test_a_known_cop_beats_the_curve_and_needs_no_temperature():
    start = T0
    known = Interval(start, start + timedelta(minutes=15), 1.3138, 0.9, None, 0.0, 1.5, cop=4.0, cop_dhw=3.0)
    c = costs(known, settings())
    assert c.cop == 4.0 and c.heat_pump == pytest.approx(1.3138 / 4.0)
    assert c.heat_pump_dhw == pytest.approx(1.3138 / 3.0)


def test_missing_sell_counts_as_zero():
    c = costs(iv(0, sell=None, surplus=10), settings())
    assert c.electricity == 0.0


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


def test_surplus_is_the_reason_when_the_buy_price_alone_would_lose():
    steps = plan([iv(0, buy=1.3138, sell=0.5, surplus=3.0)], settings(), None, None, T0)
    assert steps[0].source == HEAT_PUMP and steps[0].reason == REASON_SURPLUS


def test_a_high_sell_price_makes_the_surplus_worth_exporting():
    steps = plan([iv(0, buy=1.3138, sell=1.4, surplus=3.0)], settings(), None, None, T0)
    assert steps[0].source == GAS_BOILER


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


D1, D2 = T0.date(), (T0 + timedelta(days=1)).date()


def test_without_a_battery_all_the_excess_is_surplus():
    out, _ = solar_surplus([1.0, -2.0, 3.0], [D1] * 3)
    assert out == [1.0, 0.0, 3.0]


def test_on_a_day_the_battery_fills_anyway_all_the_excess_counts():
    # 4 kWh of room, 6 kWh of excess: it fills, so the sun before it was full counts too.
    out, full = solar_surplus([2.0, 2.0, 2.0], [D1] * 3, capacity_kwh=10, start_kwh=6)
    assert full == {D1}
    assert out == [2.0, 2.0, 2.0]


def test_on_a_day_the_battery_does_not_fill_only_the_overflow_counts():
    out, full = solar_surplus([2.0, 2.0], [D1] * 2, capacity_kwh=10, start_kwh=1)
    assert full == set() and out == [0.0, 0.0]


def test_the_night_empties_the_battery_down_to_the_reserve_only():
    # Full today; 20 kWh used overnight, but the reserve keeps 2.5 kWh: 7.5 kWh of room tomorrow.
    net = [1.0, -20.0, 5.0, 3.0]
    out, full = solar_surplus(net, [D1, D1, D2, D2], capacity_kwh=10, start_kwh=9.5, reserve_kwh=2.5)
    assert full == {D1, D2}  # 8 kWh of excess tomorrow fill the 7.5 kWh of room
    assert out == [1.0, 0.0, 5.0, 3.0]
    out, full = solar_surplus(net, [D1, D1, D2, D2], capacity_kwh=10, start_kwh=9.5, reserve_kwh=0)
    assert full == {D1} and out[2:] == [0.0, 0.0]  # 10 kWh of room tomorrow: not filled
