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
