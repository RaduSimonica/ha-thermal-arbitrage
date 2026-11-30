"""When the integration sets the heat source switch, and when it leaves it alone."""

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.heat_source_planner.const import GAS_BOILER, HEAT_PUMP
from custom_components.heat_source_planner.control import (
    MODE_AUTO,
    STATE_FAILOVER,
    STATE_FOLLOWING,
    STATE_FORCED,
    STATE_HOLD,
    STATE_NO_DATA,
    STATE_NO_SWITCH,
    STATE_OFF,
    decide,
)

NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


def d(**kw):
    base = dict(enabled=True, mode=MODE_AUTO, planned=HEAT_PUMP, current=GAS_BOILER, failover=False,
                hold_until=None, now=NOW)
    return decide(**(base | kw))


def test_follows_the_plan():
    assert d().state == STATE_FOLLOWING and d().target == HEAT_PUMP
    assert d(current=HEAT_PUMP).target is None  # already there


@pytest.mark.parametrize(("kw", "state"), [
    ({"enabled": False}, STATE_OFF),
    ({"current": None}, STATE_NO_SWITCH),
    ({"failover": True}, STATE_FAILOVER),
    ({"hold_until": NOW + timedelta(minutes=1)}, STATE_HOLD),
    ({"planned": None}, STATE_NO_DATA),
])
def test_leaves_the_switch_alone(kw, state):
    decision = d(**kw)
    assert decision.state == state and decision.target is None


def test_failover_and_hold_win_over_a_forced_mode():
    assert d(mode=GAS_BOILER, current=HEAT_PUMP, failover=True).target is None
    assert d(mode=GAS_BOILER, current=HEAT_PUMP, hold_until=NOW + timedelta(hours=1)).target is None


def test_a_hold_ends():
    assert d(hold_until=NOW).target == HEAT_PUMP


def test_a_forced_mode_needs_no_plan():
    decision = d(mode=GAS_BOILER, planned=None, current=HEAT_PUMP)
    assert decision.state == STATE_FORCED and decision.target == GAS_BOILER


# -- grid loss ------------------------------------------------------------------

from custom_components.heat_source_planner.control import STATE_GRID_LOST, GridWatch  # noqa: E402

LOST, BACK = timedelta(minutes=5), timedelta(minutes=30)


def at(minutes: float) -> datetime:
    return NOW + timedelta(minutes=minutes)


def test_short_drops_do_not_count():
    g = GridWatch()
    assert not g.update(False, at(0), LOST, BACK)
    assert g.next_deadline(LOST, BACK) == at(5)
    assert not g.update(True, at(1), LOST, BACK)  # back after a minute
    assert g.lost_since is None and g.next_deadline(LOST, BACK) is None
    assert not g.update(False, at(2), LOST, BACK)
    assert not g.update(False, at(6.9), LOST, BACK)  # the count restarted at 2
    assert g.update(False, at(7), LOST, BACK)


def test_back_only_after_a_stable_grid_and_a_drop_restarts_the_wait():
    g = GridWatch()
    g.update(False, at(0), LOST, BACK)
    assert g.update(False, at(5), LOST, BACK)
    assert g.update(True, at(60), LOST, BACK)  # back, but not for long enough
    assert g.next_deadline(LOST, BACK) == at(90)
    assert g.update(False, at(80), LOST, BACK)  # a drop: still gas
    assert g.update(True, at(85), LOST, BACK)
    assert g.update(True, at(114), LOST, BACK)  # 29 minutes since 85
    assert not g.update(True, at(115), LOST, BACK)
    assert g.lost_since is None and g.back_since is None


def test_an_unknown_grid_changes_nothing():
    g = GridWatch()
    g.update(False, at(0), LOST, BACK)
    assert g.update(None, at(10), LOST, BACK) is False  # still counting from 0, not acted on yet
    assert g.update(False, at(10), LOST, BACK)
    assert g.update(None, at(100), LOST, BACK)


def test_a_lost_grid_means_gas():
    decision = d(planned=HEAT_PUMP, current=HEAT_PUMP, grid_lost=True)
    assert decision.state == STATE_GRID_LOST and decision.target == GAS_BOILER
    assert d(current=GAS_BOILER, grid_lost=True).target is None


def test_with_overrides_the_grid_beats_a_hold_and_a_forced_heat_pump():
    hold = NOW + timedelta(hours=1)
    assert d(current=HEAT_PUMP, grid_lost=True, hold_until=hold).target == GAS_BOILER
    assert d(current=HEAT_PUMP, grid_lost=True, mode=HEAT_PUMP).target == GAS_BOILER


def test_without_overrides_a_hold_and_a_forced_heat_pump_win():
    hold = NOW + timedelta(hours=1)
    assert d(current=HEAT_PUMP, grid_lost=True, hold_until=hold, grid_overrides=False).state == STATE_HOLD
    forced = d(current=HEAT_PUMP, grid_lost=True, mode=HEAT_PUMP, grid_overrides=False)
    assert forced.state == STATE_FORCED and forced.target is None
    assert d(current=HEAT_PUMP, grid_lost=True, grid_overrides=False).target == GAS_BOILER  # the plan is overridden


def test_the_controllers_own_failover_still_wins():
    assert d(current=HEAT_PUMP, grid_lost=True, failover=True).state == STATE_FAILOVER
    assert d(enabled=False, current=HEAT_PUMP, grid_lost=True).state == STATE_OFF


# -- heat pump health -------------------------------------------------------------------

from custom_components.heat_source_planner.control import (  # noqa: E402
    STATE_BACKUP_HEATER,
    STATE_DEFROST,
    STATE_HP_ERROR,
    any_fault,
    fault,
)


@pytest.mark.parametrize(("state", "expected"), [
    ("0", False), ("0.0", False), ("7", True), ("-1", True),
    ("Normal", False), ("normal", False), ("Online", False), ("OK", False), ("off", False),
    ("Offline", True), ("E7-01", True), ("on", True),
    ("unavailable", None), ("unknown", None), ("", None), (None, None),
])
def test_what_counts_as_a_problem(state, expected):
    assert fault(state) is expected


def test_any_problem_among_several_sensors():
    assert any_fault(["0", "Normal"]) is False
    assert any_fault(["0", "A5"]) is True
    assert any_fault(["unavailable", "0"]) is False  # the one that says something is fine
    assert any_fault(["unavailable", None]) is None


def test_a_heat_pump_error_means_gas_and_beats_a_hold_and_a_forced_heat_pump():
    for kw in ({}, {"hold_until": NOW + timedelta(hours=1)}, {"mode": HEAT_PUMP}):
        decision = d(current=HEAT_PUMP, heat_pump_error=True, **kw)
        assert decision.state == STATE_HP_ERROR and decision.target == GAS_BOILER
    assert d(current=GAS_BOILER, heat_pump_error=True).target is None  # already on gas


def test_the_backup_heater_means_gas():
    decision = d(current=HEAT_PUMP, backup_heater=True)
    assert decision.state == STATE_BACKUP_HEATER and decision.target == GAS_BOILER


def test_the_controller_and_the_grid_come_before_a_heat_pump_error():
    assert d(current=HEAT_PUMP, heat_pump_error=True, failover=True).state == STATE_FAILOVER
    assert d(current=HEAT_PUMP, heat_pump_error=True, grid_lost=True).state == STATE_GRID_LOST


def test_no_switching_for_the_plan_during_a_defrost():
    decision = d(planned=HEAT_PUMP, current=GAS_BOILER, defrost=True)
    assert decision.state == STATE_DEFROST and decision.target is None
    assert d(planned=GAS_BOILER, current=GAS_BOILER, defrost=True).state == STATE_FOLLOWING  # nothing to change
    assert d(mode=GAS_BOILER, current=HEAT_PUMP, defrost=True).target is None  # a forced mode waits too
    # Safety does not wait for a defrost.
    assert d(current=HEAT_PUMP, heat_pump_error=True, defrost=True).target == GAS_BOILER
    assert d(current=HEAT_PUMP, grid_lost=True, defrost=True).target == GAS_BOILER
