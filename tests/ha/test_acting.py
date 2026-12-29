"""Acting: the Control switch, the Mode select, manual holds and the controller's failover."""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    mock_restore_cache,
    mock_restore_cache_with_extra_data,
)

from custom_components.heat_source_planner import sensor

from .conftest import NOW, set_outdoor, set_prices, setup, with_options

SOURCE = "input_boolean.heat_source"  # on = heat pump
FAILOVER = "input_boolean.failover"
CONTROL = "switch.heat_source_planner_control"
MODE = "select.heat_source_planner_mode"
STATE = "sensor.heat_source_planner_control_state"


@pytest.fixture
async def acting(hass: HomeAssistant, sensors_entry, freezer):
    """Gas has run for two hours; cheap electricity makes the heat pump the plan's choice."""
    freezer.move_to("2026-11-28 10:00:00+02:00")
    assert await async_setup_component(
        hass, "input_boolean", {"input_boolean": {"heat_source": {"initial": False}, "failover": {"initial": False}}}
    )
    freezer.move_to(NOW)
    set_prices(hass, 0.6, 0.59)  # heat pump 0.6 / 3.8 = 0.16 against gas 0.33
    set_outdoor(hass, 5)
    with_options(hass, sensors_entry, heat_source_switch=SOURCE, failover_entity=FAILOVER, switch_on_means="heat_pump")
    await setup(hass, sensors_entry)
    return sensors_entry


async def _service(hass, domain, service, entity, **data):
    await hass.services.async_call(domain, service, {"entity_id": entity} | data, blocking=True)
    await hass.async_block_till_done()


async def test_control_is_off_by_default(hass, acting):
    assert hass.states.get(CONTROL).state == "off"
    assert hass.states.get(SOURCE).state == "off"  # advice only: gas stays
    assert hass.states.get(STATE).state == "off"
    assert hass.states.get("sensor.heat_source_planner_recommended_source").state == "heat_pump"


async def test_control_follows_the_plan(hass, acting):
    await _service(hass, "switch", "turn_on", CONTROL)
    assert hass.states.get(SOURCE).state == "on"
    state = hass.states.get(STATE)
    assert state.state == "following_plan"
    assert state.attributes["last_action"] == "switched: heat_pump"


async def test_a_manual_flip_holds_then_the_plan_returns(hass, acting, freezer):
    await _service(hass, "switch", "turn_on", CONTROL)
    await _service(hass, "input_boolean", "turn_off", SOURCE)  # someone picks gas by hand
    assert hass.states.get(SOURCE).state == "off"
    assert hass.states.get(STATE).state == "manual_hold"
    freezer.move_to(dt_util.parse_datetime(NOW) + timedelta(hours=1, minutes=15, seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "off"  # still holding after an hour
    freezer.move_to(dt_util.parse_datetime(NOW) + timedelta(hours=2, minutes=15, seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "on"  # two hours later the plan takes over again
    assert hass.states.get(STATE).state == "following_plan"


async def test_choosing_a_mode_ends_a_hold(hass, acting, freezer):
    await _service(hass, "switch", "turn_on", CONTROL)
    await _service(hass, "input_boolean", "turn_off", SOURCE)
    await _service(hass, "select", "select_option", MODE, option="auto")
    assert acting.runtime_data.hold_until is None
    # The plan still lets gas, picked by hand just now, run its 15 minutes first.
    assert hass.states.get(SOURCE).state == "off"
    assert hass.states.get("sensor.heat_source_planner_recommended_source").attributes["reason"] == "min_run_time"
    freezer.move_to(dt_util.parse_datetime(NOW) + timedelta(minutes=15, seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "on"


async def test_hands_off_during_the_controllers_failover(hass, acting):
    await _service(hass, "input_boolean", "turn_on", FAILOVER)
    await _service(hass, "switch", "turn_on", CONTROL)
    assert hass.states.get(SOURCE).state == "off"
    assert hass.states.get(STATE).state == "failover"
    await _service(hass, "input_boolean", "turn_off", FAILOVER)
    assert hass.states.get(SOURCE).state == "on"  # the failover is over: follow the plan


async def test_a_forced_mode(hass, acting):
    await _service(hass, "switch", "turn_on", CONTROL)
    await _service(hass, "select", "select_option", MODE, option="gas_boiler")
    assert hass.states.get(SOURCE).state == "off"
    assert hass.states.get(STATE).state == "forced"
    assert hass.states.get(MODE).state == "gas_boiler"


async def test_no_switching_on_missing_data(hass, acting):
    hass.states.async_remove("sensor.outdoor")
    await hass.async_block_till_done()
    await acting.runtime_data.async_refresh()
    await _service(hass, "switch", "turn_on", CONTROL)
    assert hass.states.get(SOURCE).state == "off"
    assert hass.states.get(STATE).state == "no_data"


async def test_a_flip_while_control_is_off_starts_no_hold(hass, acting):
    await _service(hass, "input_boolean", "turn_on", SOURCE)
    await _service(hass, "input_boolean", "turn_off", SOURCE)
    assert acting.runtime_data.hold_until is None


async def test_control_and_mode_survive_a_restart(hass, sensors_entry, freezer):
    mock_restore_cache(hass, [State(CONTROL, "on"), State(MODE, "gas_boiler")])
    freezer.move_to("2026-11-28 10:00:00+02:00")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"heat_source": {"initial": True}}})
    freezer.move_to(NOW)
    set_prices(hass, 0.6, 0.59)
    set_outdoor(hass, 5)
    with_options(hass, sensors_entry, heat_source_switch=SOURCE)
    await setup(hass, sensors_entry)
    assert hass.states.get(CONTROL).state == "on"
    assert hass.states.get(MODE).state == "gas_boiler"
    assert hass.states.get(SOURCE).state == "off"  # forced to gas after the restart


async def test_own_changes_are_not_taken_for_manual_ones(hass, acting):
    await _service(hass, "switch", "turn_on", CONTROL)
    assert hass.states.get(SOURCE).state == "on"
    assert acting.runtime_data.hold_until is None
    assert hass.states.get(SOURCE).context.id != Context().id


async def test_a_late_confirmation_without_our_context_is_still_ours(hass, acting):
    """ESPHome may confirm the new state after HA has dropped the command's context."""
    coordinator = acting.runtime_data
    await _service(hass, "switch", "turn_on", CONTROL)
    assert hass.states.get(SOURCE).state == "on"
    # The device reports the state again, as a fresh change with an unknown context.
    hass.states.async_set(SOURCE, "off", context=Context())
    await hass.async_block_till_done()
    hass.states.async_set(SOURCE, "on", context=Context())
    await hass.async_block_till_done()
    assert coordinator.hold_until is not None  # the flip to "off" was someone else's ...
    coordinator.hold_until = None
    coordinator._requested = ("off", dt_util.utcnow())
    hass.states.async_set(SOURCE, "off", context=Context())
    await hass.async_block_till_done()
    assert coordinator.hold_until is None  # ... but a change to what we just asked for is ours


async def _at(hass, freezer, after: timedelta) -> None:
    freezer.move_to(dt_util.parse_datetime(NOW) + after)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_the_plan_returns_as_soon_as_a_hold_ends(hass, acting, freezer):
    await _service(hass, "switch", "turn_on", CONTROL)
    await _service(hass, "input_boolean", "turn_off", SOURCE)  # held until 14:00:30
    await _at(hass, freezer, timedelta(hours=2, seconds=-20))  # the 14:00:02 tick: still held
    assert hass.states.get(SOURCE).state == "off"
    await _at(hass, freezer, timedelta(hours=2, seconds=2))  # no tick until 14:15
    assert hass.states.get(SOURCE).state == "on"


async def test_the_plan_returns_as_soon_as_the_minimum_run_time_ends(hass, acting, freezer):
    await _service(hass, "switch", "turn_on", CONTROL)
    await _service(hass, "input_boolean", "turn_off", SOURCE)
    await _service(hass, "select", "select_option", MODE, option="auto")  # gas must run until 12:15:30
    await _at(hass, freezer, timedelta(minutes=14, seconds=40))  # the 12:15:02 tick: not yet
    assert hass.states.get(SOURCE).state == "off"
    await _at(hass, freezer, timedelta(minutes=15, seconds=2))
    assert hass.states.get(SOURCE).state == "on"


async def _restart(hass, sensors_entry, freezer, kept: dict) -> None:
    """Gas selected; the switch comes back at NOW (a restart), the plan prefers the heat pump."""
    mock_restore_cache_with_extra_data(hass, [(State(CONTROL, "on"), kept)])
    freezer.move_to(NOW)
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"heat_source": {"initial": False}}})
    set_prices(hass, 0.6, 0.59)
    set_outdoor(hass, 5)
    with_options(hass, sensors_entry, heat_source_switch=SOURCE)
    await setup(hass, sensors_entry)


async def test_a_manual_hold_survives_a_restart(hass, sensors_entry, freezer):
    until = dt_util.parse_datetime(NOW) + timedelta(hours=1)
    await _restart(hass, sensors_entry, freezer, {"hold_until": until.isoformat()})
    assert hass.states.get(SOURCE).state == "off"
    assert hass.states.get(STATE).state == "manual_hold"
    await _at(hass, freezer, timedelta(hours=1, seconds=2))
    assert hass.states.get(SOURCE).state == "on"


async def test_a_restart_does_not_start_the_minimum_run_time_again(hass, sensors_entry, freezer):
    since = dt_util.parse_datetime(NOW) - timedelta(hours=2)
    await _restart(hass, sensors_entry, freezer, {"source": "gas_boiler", "source_since": since.isoformat()})
    assert hass.states.get(SOURCE).state == "on"  # gas ran for two hours, not since the restart


async def test_the_measured_cop_survives_a_restart(hass, sensors_entry, freezer):
    end = dt_util.parse_datetime(NOW) - timedelta(minutes=5)
    kept = {"entity": "sensor.cop", "start": (end - timedelta(minutes=30)).isoformat(), "end": end.isoformat(),
            "value": 4.2, "temperature": 5.0}
    with_options(hass, sensors_entry, cop_heating_entity="sensor.cop")
    await _restart(hass, sensors_entry, freezer, {"cop": kept})
    assert float(hass.states.get("sensor.heat_source_planner_cop").state) == 4.2
    entity, span = sensors_entry.runtime_data.cop_to_keep()
    assert entity == "sensor.cop" and span.cop == 4.2 and span.end == end


async def test_a_measured_cop_of_another_sensor_is_not_kept(hass, sensors_entry, freezer):
    end = dt_util.parse_datetime(NOW)
    kept = {"entity": "sensor.old", "start": (end - timedelta(minutes=30)).isoformat(), "end": end.isoformat(),
            "value": 4.2, "temperature": 5.0}
    with_options(hass, sensors_entry, cop_heating_entity="sensor.cop")
    await _restart(hass, sensors_entry, freezer, {"cop": kept})
    assert float(hass.states.get("sensor.heat_source_planner_cop").state) == 3.8  # the curve


async def test_a_restart_without_kept_data_still_waits_the_minimum_run_time(hass, sensors_entry, freezer):
    await _restart(hass, sensors_entry, freezer, {})
    assert hass.states.get(SOURCE).state == "off"


LAST = "sensor.heat_source_planner_last_switch_reason"


async def test_the_reason_of_the_last_switch(hass, acting, freezer):
    assert hass.states.get(LAST).state == "unknown"
    await _service(hass, "switch", "turn_on", CONTROL)
    state = hass.states.get(LAST)
    assert state.state == "heat_pump_cheaper"
    assert (state.attributes["source"], state.attributes["reason"]) == ("heat_pump", "cheaper")
    assert dt_util.parse_datetime(state.attributes["at"]) == dt_util.parse_datetime(NOW)
    set_prices(hass, 2.0, 0.59)  # gas is cheaper now, but the heat pump must run its 30 minutes first
    await hass.async_block_till_done()
    assert hass.states.get("sensor.heat_source_planner_recommended_source").attributes["reason"] == "min_run_time"
    assert hass.states.get(LAST).state == "heat_pump_cheaper"  # about the switch, not about now
    await _at(hass, freezer, timedelta(minutes=31))
    assert hass.states.get(SOURCE).state == "off"
    assert hass.states.get(LAST).state == "gas_boiler_cheaper"


async def test_the_reason_of_a_forced_switch(hass, acting):
    await _service(hass, "select", "select_option", MODE, option="heat_pump")
    await _service(hass, "switch", "turn_on", CONTROL)
    assert hass.states.get(LAST).state == "heat_pump_forced"


@pytest.mark.parametrize("control", [True, False])
async def test_a_change_by_hand_is_a_reason_too(hass, acting, control):
    if control:
        await _service(hass, "switch", "turn_on", CONTROL)
    else:
        await _service(hass, "input_boolean", "turn_on", SOURCE)
        assert hass.states.get(LAST).state == "heat_pump_manual"
    await _service(hass, "input_boolean", "turn_off", SOURCE)
    assert hass.states.get(LAST).state == "gas_boiler_manual"


@pytest.mark.parametrize(
    ("kept", "expected"),
    [
        ({"source": "gas_boiler", "reason": "battery_low", "at": "2026-11-28T09:00:00+00:00"}, "gas_boiler_battery_low"),
        ({"source": "gas_boiler", "reason": "gone", "at": "2026-11-28T09:00:00+00:00"}, "unknown"),
        ({}, "unknown"),
    ],
)
async def test_the_reason_survives_a_restart(hass, sensors_entry, kept, expected):
    mock_restore_cache_with_extra_data(hass, [(State(LAST, "unknown"), kept)])
    await setup(hass, sensors_entry)
    assert hass.states.get(LAST).state == expected


@pytest.mark.parametrize("language", ["en", "ro"])
def test_every_switch_reason_has_a_text(language):
    path = Path(sensor.__file__).parent / "translations" / f"{language}.json"
    texts = json.loads(path.read_text())["entity"]["sensor"]["last_switch_reason"]["state"]
    assert set(texts) == set(sensor.LAST_SWITCH_STATES)
    assert len(set(texts.values())) == len(texts)
