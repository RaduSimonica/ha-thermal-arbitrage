"""The battery and the sun: start and stop levels set with number entities, read as they change."""

from homeassistant.core import HomeAssistant, State
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import mock_restore_cache

from .conftest import NOW, RECOMMENDED, SOLAR, set_outdoor, set_power, set_prices, setup, with_options

BATTERY = "sensor.battery_soc"
SOURCE = "input_boolean.heat_source"  # on = heat pump
CONTROL = "switch.heat_source_planner_control"
SUN_START = "number.heat_source_planner_solar_start"
SUN_STOP = "number.heat_source_planner_solar_stop"
BATTERY_START = "number.heat_source_planner_battery_start"
BATTERY_STOP = "number.heat_source_planner_battery_stop"


def _battery(hass: HomeAssistant, pct: float) -> None:
    hass.states.async_set(BATTERY, str(pct), {"unit_of_measurement": "%"})


def _recommended(hass: HomeAssistant) -> tuple[str, str]:
    state = hass.states.get(RECOMMENDED)
    return state.state, state.attributes["reason"]


async def _set(hass: HomeAssistant, entity: str, value: float) -> None:
    await hass.services.async_call("number", "set_value", {"entity_id": entity, "value": value}, blocking=True)
    await hass.async_block_till_done()


async def test_a_low_battery_keeps_the_heat_pump_off_even_in_the_sun(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)
    set_power(hass, SOLAR, 4000)
    _battery(hass, 45)  # under the default start level of 50 %
    with_options(hass, sensors_entry, solar_power_entity=SOLAR, battery_soc_entity=BATTERY)
    await setup(hass, sensors_entry)
    assert _recommended(hass) == ("gas_boiler", "battery_low")
    assert hass.states.get(RECOMMENDED).attributes["battery_low"] is True
    _battery(hass, 50)  # the change alone decides again: no tick needed
    await hass.async_block_till_done()
    assert _recommended(hass) == ("heat_pump", "sun")
    await _set(hass, BATTERY_START, 60)
    assert _recommended(hass) == ("gas_boiler", "battery_low")


async def test_a_running_heat_pump_goes_to_gas_below_the_stop_level_at_once(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"heat_source": {"initial": True}}})
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)
    set_power(hass, SOLAR, 4000)
    _battery(hass, 40)  # under the start level, but the heat pump already runs: the stop level (30 %) counts
    with_options(
        hass, sensors_entry, heat_source_switch=SOURCE, solar_power_entity=SOLAR, battery_soc_entity=BATTERY,
    )
    await setup(hass, sensors_entry)
    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "on"
    assert _recommended(hass) == ("heat_pump", "sun")
    _battery(hass, 29)  # the heat pump started just now, but the minimum run time does not hold it
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "off"
    assert _recommended(hass) == ("gas_boiler", "battery_low")
    _battery(hass, 45)  # back over the stop level, but not over the start level: still gas
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "off"


async def test_the_solar_levels_are_numbers_and_solar_changes_are_followed(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)
    set_power(hass, SOLAR, 1000)
    with_options(hass, sensors_entry, solar_power_entity=SOLAR)
    await setup(hass, sensors_entry)
    assert float(hass.states.get(SUN_START).state) == 2.0 and float(hass.states.get(SUN_STOP).state) == 1.5
    assert _recommended(hass)[0] == "gas_boiler"
    set_power(hass, SOLAR, 2500)
    await hass.async_block_till_done()
    assert _recommended(hass) == ("heat_pump", "sun")
    await _set(hass, SUN_START, 3.0)  # a run on sun goes on down to the stop level (1.5 kW)
    assert _recommended(hass) == ("heat_pump", "sun")
    await _set(hass, SUN_STOP, 2.6)  # a stop above what the panels make now ends it
    assert _recommended(hass)[0] == "gas_boiler"
    await _set(hass, SUN_STOP, 1.0)  # not sunny any more, so the start level (3 kW) counts
    assert _recommended(hass)[0] == "gas_boiler"


async def test_the_old_sun_option_is_the_first_solar_start_and_numbers_survive_a_restart(hass, sensors_entry, freezer):
    mock_restore_cache(hass, [State(BATTERY_START, "70"), State(BATTERY_STOP, "40")])
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)
    with_options(hass, sensors_entry, sun_min_kw=4)
    await setup(hass, sensors_entry)
    assert float(hass.states.get(SUN_START).state) == 4.0
    assert float(hass.states.get(SUN_STOP).state) == 3.0  # three quarters, as before
    assert float(hass.states.get(BATTERY_START).state) == 70
    assert float(hass.states.get(BATTERY_STOP).state) == 40
