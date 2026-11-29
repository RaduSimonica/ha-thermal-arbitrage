"""Whether to set the heat source switch, and to what. Plain Python.

The integration acts only when the *Control* switch is on, and only on the heat source
switch, never on the heat demand. It leaves the switch alone while the controller's own
failover runs, and for a while after anyone else flips it (a manual choice wins). When the
grid is gone for a while it goes to gas until the grid has been stable for a while. In
``auto`` it follows the plan's choice for now, which already keeps the minimum run times
and the margin, so the switch cannot flap; the other modes force a source.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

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
STATE_GRID_LOST = "grid_lost"  # the grid is gone (or not back for long enough): gas
STATES = (
    STATE_OFF, STATE_FOLLOWING, STATE_FORCED, STATE_HOLD, STATE_FAILOVER, STATE_NO_DATA, STATE_NO_SWITCH,
    STATE_GRID_LOST,
)


@dataclass(frozen=True, slots=True)
class Decision:
    state: str
    target: str | None = None  # the source to switch to, or None to leave the switch as it is


@dataclass(slots=True)
class GridWatch:
    """Gas after the grid has been gone for a while; back only after it has been stable for a while.

    A drop while waiting for a stable grid restarts the wait. An unknown grid state changes nothing.
    """

    lost_since: datetime | None = None
    back_since: datetime | None = None
    active: bool = False  # on gas because of the grid

    def update(self, connected: bool | None, now: datetime, lost_after: timedelta, back_after: timedelta) -> bool:
        if connected is None:
            return self.active
        if not connected:
            self.back_since = None
            if self.lost_since is None:
                self.lost_since = now
            if now - self.lost_since >= lost_after:
                self.active = True
        elif self.active:
            if self.back_since is None:
                self.back_since = now
            if now - self.back_since >= back_after:
                self.active, self.lost_since, self.back_since = False, None, None
        else:
            self.lost_since = None
        return self.active

    def next_deadline(self, lost_after: timedelta, back_after: timedelta) -> datetime | None:
        """When the state may change without anything else happening (to wake up then)."""
        if not self.active and self.lost_since is not None:
            return self.lost_since + lost_after
        if self.active and self.back_since is not None:
            return self.back_since + back_after
        return None


def decide(
    *,
    enabled: bool,
    mode: str,
    planned: str | None,
    current: str | None,
    failover: bool,
    hold_until: datetime | None,
    now: datetime,
    grid_lost: bool = False,
    grid_overrides: bool = True,
) -> Decision:
    """``current`` is the source the switch selects now (None if it is unavailable).

    A lost grid means gas. With ``grid_overrides`` it also beats a manual hold and a forced
    heat pump; without, those win and the grid only overrides the plan.
    """
    if not enabled:
        return Decision(STATE_OFF)
    if current is None:
        return Decision(STATE_NO_SWITCH)
    if failover:
        return Decision(STATE_FAILOVER)
    if grid_lost and grid_overrides:
        return Decision(STATE_GRID_LOST, GAS_BOILER if current != GAS_BOILER else None)
    if hold_until is not None and now < hold_until:
        return Decision(STATE_HOLD)
    if grid_lost and mode != HEAT_PUMP:
        return Decision(STATE_GRID_LOST, GAS_BOILER if current != GAS_BOILER else None)
    if mode in (HEAT_PUMP, GAS_BOILER):
        state, target = STATE_FORCED, mode
    elif planned is None:
        return Decision(STATE_NO_DATA)
    else:
        state, target = STATE_FOLLOWING, planned
    return Decision(state, target if target != current else None)
