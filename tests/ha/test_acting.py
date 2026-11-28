"""Acting: the Control switch, the Mode select, manual holds and the controller's failover."""

from datetime import timedelta

import pytest
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed, mock_restore_cache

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
