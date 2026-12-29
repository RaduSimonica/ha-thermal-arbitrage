"""Whether to set the heat source switch, and to what. Plain Python.

The integration acts only when the *Control* switch is on, and only on the heat source
switch, never on the heat demand. It leaves the switch alone while the controller's own
failover runs, and for a while after anyone else flips it (a manual choice wins). When the
grid is gone for a while it goes to gas until the grid has been stable for a while; the same
when the heat pump reports an error or runs its backup heater. During a defrost it does not
switch for the plan. In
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
STATE_HP_ERROR = "heat_pump_error"  # the heat pump reports an error (or has not been clear for long enough): gas
STATE_BACKUP_HEATER = "backup_heater"  # the heat pump ran its backup heater (resistive, COP 1): gas for a while
STATE_DEFROST = "defrost"  # the heat pump defrosts: no switching for the plan until it is done
STATES = (
    STATE_OFF, STATE_FOLLOWING, STATE_FORCED, STATE_HOLD, STATE_FAILOVER, STATE_NO_DATA, STATE_NO_SWITCH,
    STATE_GRID_LOST, STATE_HP_ERROR, STATE_BACKUP_HEATER, STATE_DEFROST,
)

# Text states that mean "no error" (any other text does), e.g. ESPAltherma's "Normal" or "Online".
OK_TEXTS = frozenset({"normal", "ok", "online", "none", "no error", "no_error", "off", "false"})
UNKNOWN_STATES = frozenset({"unknown", "unavailable", ""})


def fault(state: str | None) -> bool | None:
    """Whether one sensor reports a problem: on, a number other than 0, or a text other than OK_TEXTS.

    None when it says nothing (missing, unknown, unavailable): that changes nothing.
    """
    if state is None:
        return None
    text = state.strip().lower()
    if text in UNKNOWN_STATES:
        return None
    if text in ("on", "true"):
        return True
    try:
        return float(text) != 0
    except ValueError:
        return text not in OK_TEXTS


def any_fault(states: list[str | None]) -> bool | None:
    """True if any sensor reports a problem, False if all that say something are fine, None if none says anything."""
    found = [f for f in (fault(s) for s in states) if f is not None]
    if not found:
        return None
    return any(found)


REASON_MANUAL = "manual"  # someone else flipped the switch: by hand, or another automation


@dataclass(frozen=True, slots=True)
class LastSwitch:
    """The last change of source: to which, why (a plan reason, a state that sets a source, or manual), and when."""

    source: str
    reason: str
    at: datetime


@dataclass(frozen=True, slots=True)
class Decision:
    state: str
    target: str | None = None  # the source to switch to, or None to leave the switch as it is


@dataclass(slots=True)
class Watch:
    """Active after a problem has lasted a while; inactive again only after it has been clear for a while.

    A problem while waiting for the all-clear restarts the wait. An unknown state changes nothing.
    Used for the grid (``connected``) and the heat pump (``connected`` = no error).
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


GridWatch = Watch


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
    heat_pump_error: bool = False,
    backup_heater: bool = False,
    defrost: bool = False,
) -> Decision:
    """``current`` is the source the switch selects now (None if it is unavailable).

    A lost grid means gas. With ``grid_overrides`` it also beats a manual hold and a forced
    heat pump; without, those win and the grid only overrides the plan. A heat pump error or its
    backup heater always means gas (otherwise the house may go without heat, or heat at COP 1).
    During a defrost a change for the plan or the mode waits until the defrost is over.
    """
    if not enabled:
        return Decision(STATE_OFF)
    if current is None:
        return Decision(STATE_NO_SWITCH)
    if failover:
        return Decision(STATE_FAILOVER)
    if grid_lost and grid_overrides:
        return Decision(STATE_GRID_LOST, GAS_BOILER if current != GAS_BOILER else None)
    if heat_pump_error:
        return Decision(STATE_HP_ERROR, GAS_BOILER if current != GAS_BOILER else None)
    if backup_heater:
        return Decision(STATE_BACKUP_HEATER, GAS_BOILER if current != GAS_BOILER else None)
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
    if target == current:
        return Decision(state)
    if defrost:
        return Decision(STATE_DEFROST)
    return Decision(state, target)
