"""Whether to set the heat source switch, and to what. Plain Python.

The integration acts only when the *Control* switch is on, and only on the heat source
switch, never on the heat demand. It leaves the switch alone while the controller's own
failover runs, and for a while after anyone else flips it (a manual choice wins). In
``auto`` it follows the plan's choice for now, which already keeps the minimum run times
and the margin, so the switch cannot flap; the other modes force a source.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .const import GAS_BOILER, HEAT_PUMP

MODE_AUTO = "auto"
MODES = (MODE_AUTO, HEAT_PUMP, GAS_BOILER)

STATE_OFF = "off"  # advice only
STATE_FOLLOWING = "following_plan"
STATE_FORCED = "forced"
STATE_HOLD = "manual_hold"  # someone else flipped the switch: wait
STATE_FAILOVER = "failover"  # the controller's own failover runs: wait
STATE_NO_DATA = "no_data"  # no recommendation: never switch on missing data
STATE_NO_SWITCH = "no_switch"  # no heat source switch set, or it is unavailable
STATES = (STATE_OFF, STATE_FOLLOWING, STATE_FORCED, STATE_HOLD, STATE_FAILOVER, STATE_NO_DATA, STATE_NO_SWITCH)


@dataclass(frozen=True, slots=True)
class Decision:
    state: str
    target: str | None = None  # the source to switch to, or None to leave the switch as it is


def decide(
    *,
    enabled: bool,
    mode: str,
    planned: str | None,
    current: str | None,
    failover: bool,
    hold_until: datetime | None,
    now: datetime,
) -> Decision:
    """``current`` is the source the switch selects now (None if it is unavailable)."""
    if not enabled:
        return Decision(STATE_OFF)
    if current is None:
        return Decision(STATE_NO_SWITCH)
    if failover:
        return Decision(STATE_FAILOVER)
    if hold_until is not None and now < hold_until:
        return Decision(STATE_HOLD)
    if mode in (HEAT_PUMP, GAS_BOILER):
        state, target = STATE_FORCED, mode
    elif planned is None:
        return Decision(STATE_NO_DATA)
    else:
        state, target = STATE_FOLLOWING, planned
    return Decision(state, target if target != current else None)
