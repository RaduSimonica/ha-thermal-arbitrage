"""Grid-loss failover: gas after the grid has been gone a while, the plan again once it is stable."""

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import NOW, set_outdoor, set_prices, setup, with_options

SOURCE = "input_boolean.heat_source"  # on = heat pump
GRID = "sensor.ac_input"
CONTROL = "switch.heat_source_planner_control"
MODE = "select.heat_source_planner_mode"
STATE = "sensor.heat_source_planner_control_state"
T0 = dt_util.parse_datetime(NOW)


async def _start(hass, entry, freezer, control=True, **options):
    """The heat pump is the plan's choice and runs; the grid is there."""
    freezer.move_to("2026-11-28 10:00:00+02:00")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"heat_source": {"initial": True}}})
    hass.states.async_set(GRID, "grid")
    freezer.move_to(NOW)
    set_prices(hass, 0.6, 0.59)
    set_outdoor(hass, 5)
    with_options(hass, entry, heat_source_switch=SOURCE, grid_state_entity=GRID, **options)
    await setup(hass, entry)
    if control:
        await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
        await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "on"


async def _at(hass, freezer, minutes: float, grid: str | None = None):
    freezer.move_to(T0 + timedelta(minutes=minutes))
    if grid is not None:
        hass.states.async_set(GRID, grid)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_gas_after_five_minutes_without_the_grid(hass: HomeAssistant, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer)
    await _at(hass, freezer, 1, "not_connected")
    await _at(hass, freezer, 5.9)
    assert hass.states.get(SOURCE).state == "on"  # a short drop does not count
    await _at(hass, freezer, 6.1)  # woken at the deadline, not at the next quarter hour
    assert hass.states.get(SOURCE).state == "off"
    state = hass.states.get(STATE)
    assert state.state == "grid_lost" and state.attributes["grid_lost_since"]


async def test_back_to_the_plan_after_thirty_stable_minutes(hass, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer)
    await _at(hass, freezer, 1, "not_connected")
    await _at(hass, freezer, 7)
    await _at(hass, freezer, 20, "grid")
    await _at(hass, freezer, 40, "not_connected")  # dropped again before the 30 minutes
    await _at(hass, freezer, 41, "grid")
    await _at(hass, freezer, 70.9)
    assert hass.states.get(SOURCE).state == "off"  # 29.9 minutes since it came back
    await _at(hass, freezer, 71.1)
    assert hass.states.get(SOURCE).state == "on"  # stable for 30 minutes: the plan (heat pump) again
    assert hass.states.get(STATE).state == "following_plan"


async def test_nothing_happens_while_control_is_off(hass, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer, control=False)
    await _at(hass, freezer, 1, "not_connected")
    await _at(hass, freezer, 30)
    assert hass.states.get(SOURCE).state == "on"
    assert hass.states.get(STATE).state == "off"


async def test_the_grid_beats_a_forced_heat_pump_by_default(hass, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer)
    await hass.services.async_call("select", "select_option", {"entity_id": MODE, "option": "heat_pump"}, blocking=True)
    await _at(hass, freezer, 1, "not_connected")
    await _at(hass, freezer, 7)
    assert hass.states.get(SOURCE).state == "off"


@pytest.mark.parametrize("overrides", [False])
async def test_without_override_a_forced_heat_pump_stays(hass, sensors_entry, freezer, overrides):
    await _start(hass, sensors_entry, freezer, grid_overrides=overrides)
    await hass.services.async_call("select", "select_option", {"entity_id": MODE, "option": "heat_pump"}, blocking=True)
    await _at(hass, freezer, 1, "not_connected")
    await _at(hass, freezer, 7)
    assert hass.states.get(SOURCE).state == "on"
    assert hass.states.get(STATE).state == "forced"


async def test_a_custom_connected_state(hass, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer, grid_connected_state="on")
    hass.states.async_set(GRID, "on")
    await hass.async_block_till_done()
    await _at(hass, freezer, 1, "off")
    await _at(hass, freezer, 7)
    assert hass.states.get(SOURCE).state == "off"


async def test_an_unavailable_grid_sensor_is_not_a_lost_grid(hass, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer)
    await _at(hass, freezer, 1, "unavailable")
    await _at(hass, freezer, 30)
    assert hass.states.get(SOURCE).state == "on"
