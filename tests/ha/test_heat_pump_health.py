"""Heat pump health: an error or the backup heater means gas for a while; a defrost holds the switch."""

from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import NOW, set_outdoor, set_prices, setup, with_options

SOURCE = "input_boolean.heat_source"  # on = heat pump
IU = "sensor.iu_error_code"
OU = "sensor.ou_error_type"
BUH1 = "binary_sensor.buh_step1"
BUH2 = "binary_sensor.buh_step2"
DEFROST = "binary_sensor.defrost"
CONTROL = "switch.heat_source_planner_control"
MODE = "select.heat_source_planner_mode"
STATE = "sensor.heat_source_planner_control_state"
T0 = dt_util.parse_datetime(NOW)


async def _start(hass, entry, freezer, buy: float = 0.6, **options):
    """The heat pump is the plan's choice (cheap electricity) and runs; no errors."""
    freezer.move_to("2026-11-28 10:00:00+02:00")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"heat_source": {"initial": True}}})
    for entity, state in ((IU, "0"), (OU, "Normal"), (BUH1, "off"), (BUH2, "off"), (DEFROST, "off")):
        hass.states.async_set(entity, state)
    freezer.move_to(NOW)
    set_prices(hass, buy, 0.59)
    set_outdoor(hass, 5)
    with_options(
        hass, entry, heat_source_switch=SOURCE, heat_pump_error_entities=[IU, OU],
        backup_heater_entities=[BUH1, BUH2], defrost_entity=DEFROST, **options,
    )
    await setup(hass, entry)
    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "on"


async def _at(hass, freezer, minutes: float, **states):
    freezer.move_to(T0 + timedelta(minutes=minutes))
    for entity, state in states.items():
        hass.states.async_set(entity, state)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _source(hass) -> str:
    return hass.states.get(SOURCE).state


async def test_gas_after_five_minutes_of_an_error_and_back_after_thirty_clear(hass: HomeAssistant, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer)
    await _at(hass, freezer, 1, **{IU: "89"})
    await _at(hass, freezer, 5.9)
    assert _source(hass) == "on"  # a short error does not count
    await _at(hass, freezer, 6.1)  # woken at the deadline
    assert _source(hass) == "off"
    state = hass.states.get(STATE)
    assert state.state == "heat_pump_error" and state.attributes["heat_pump_error_since"]
    await _at(hass, freezer, 10, **{IU: "0"})
    await _at(hass, freezer, 20, **{OU: "Abnormal"})  # another error before the 30 minutes: wait again
    await _at(hass, freezer, 21, **{OU: "Normal"})
    await _at(hass, freezer, 50.9)
    assert _source(hass) == "off"
    await _at(hass, freezer, 51.1)
    assert _source(hass) == "on"  # clear for 30 minutes: the plan (heat pump) again
    assert hass.states.get(STATE).state == "following_plan"


async def test_an_error_beats_the_sun_and_a_forced_heat_pump(hass, sensors_entry, freezer):
    hass.states.async_set("sensor.solar", "4000", {"unit_of_measurement": "W"})
    await _start(hass, sensors_entry, freezer, buy=1.49, solar_power_entity="sensor.solar")
    await hass.services.async_call("select", "select_option", {"entity_id": MODE, "option": "heat_pump"}, blocking=True)
    await _at(hass, freezer, 1, **{IU: "89"})
    await _at(hass, freezer, 7)
    assert _source(hass) == "off"


async def test_an_unavailable_error_sensor_is_not_an_error(hass, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer)
    await _at(hass, freezer, 1, **{IU: "unavailable", OU: "unavailable"})
    await _at(hass, freezer, 30)
    assert _source(hass) == "on"


async def test_the_backup_heater_means_gas_for_two_hours(hass, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer)
    await _at(hass, freezer, 1, **{BUH2: "on"})
    await _at(hass, freezer, 10.9)
    assert _source(hass) == "on"
    await _at(hass, freezer, 11.1)
    assert _source(hass) == "off"
    assert hass.states.get(STATE).state == "backup_heater"
    await _at(hass, freezer, 12, **{BUH2: "off"})  # stops once the heat pump is off
    await _at(hass, freezer, 131.9)
    assert _source(hass) == "off"
    await _at(hass, freezer, 132.1)
    assert _source(hass) == "on"  # two hours of gas, then the heat pump may try again


async def test_no_switch_during_a_defrost(hass, sensors_entry, freezer):
    await _start(hass, sensors_entry, freezer)
    await _at(hass, freezer, 1, **{DEFROST: "on"})
    await hass.services.async_call("select", "select_option", {"entity_id": MODE, "option": "gas_boiler"}, blocking=True)
    await hass.async_block_till_done()
    assert _source(hass) == "on"
    assert hass.states.get(STATE).state == "defrost"
    await _at(hass, freezer, 5, **{DEFROST: "off"})
    assert _source(hass) == "off"  # the change waited for the end of the defrost
    assert hass.states.get(STATE).state == "forced"
