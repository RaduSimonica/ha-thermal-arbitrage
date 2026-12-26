"""The battery and the sun: start and stop levels set with number entities, read as they change."""

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import mock_restore_cache

from custom_components.heat_source_planner.const import DOMAIN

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


async def _running_heat_pump(hass, entry, freezer, buy: float, soc: float) -> None:
    """The heat pump has run for two hours, the sun shines, Control is on."""
    freezer.move_to("2026-11-28 10:00:00+02:00")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"heat_source": {"initial": True}}})
    freezer.move_to(NOW)
    set_prices(hass, buy, 0.59)
    set_outdoor(hass, 5)
    set_power(hass, SOLAR, 4000)
    _battery(hass, soc)
    with_options(hass, entry, heat_source_switch=SOURCE, solar_power_entity=SOLAR, battery_soc_entity=BATTERY)
    await setup(hass, entry)
    await hass.services.async_call("switch", "turn_on", {"entity_id": CONTROL}, blocking=True)
    await hass.async_block_till_done()


async def test_a_run_on_the_sun_ends_below_the_stop_level(hass, sensors_entry, freezer):
    await _running_heat_pump(hass, sensors_entry, freezer, buy=1.49, soc=40)
    # Under the start level, but the heat pump already runs: the stop level (30 %) counts.
    assert hass.states.get(SOURCE).state == "on"
    assert _recommended(hass) == ("heat_pump", "sun")
    _battery(hass, 29)
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "off"
    assert _recommended(hass) == ("gas_boiler", "battery_low")
    _battery(hass, 45)  # back over the stop level, but not over the start level: still gas
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "off"


async def test_an_empty_battery_does_not_stop_a_heat_pump_that_is_cheaper(hass, sensors_entry, freezer):
    await _running_heat_pump(hass, sensors_entry, freezer, buy=1.0, soc=40)  # 0.26 against gas 0.33
    set_power(hass, SOLAR, 0)
    _battery(hass, 24)
    await hass.async_block_till_done()
    assert hass.states.get(SOURCE).state == "on"
    assert _recommended(hass) == ("heat_pump", "cheaper")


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
    with_options(hass, sensors_entry, sun_min_kw=4, solar_power_entity=SOLAR, battery_soc_entity=BATTERY)
    await setup(hass, sensors_entry)
    assert float(hass.states.get(SUN_START).state) == 4.0
    assert float(hass.states.get(SUN_STOP).state) == 3.0  # three quarters, as before
    assert float(hass.states.get(BATTERY_START).state) == 70
    assert float(hass.states.get(BATTERY_STOP).state) == 40


async def test_levels_without_their_sensor_are_not_offered(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)
    with_options(hass, sensors_entry, solar_power_entity=SOLAR, battery_soc_entity=BATTERY)
    await setup(hass, sensors_entry)
    assert hass.states.get(BATTERY_START) is not None and hass.states.get(SUN_START) is not None
    with_options(hass, sensors_entry, battery_soc_entity=None)  # cleared: the entry reloads
    await hass.async_block_till_done()
    assert hass.states.get(BATTERY_START) is None and hass.states.get(BATTERY_STOP) is None
    assert er.async_get(hass).async_get_entity_id("number", DOMAIN, f"{sensors_entry.entry_id}_battery_start") is None
    assert hass.states.get(SUN_START) is not None
    assert hass.states.get("number.heat_source_planner_prefer_heat_pump_up_to") is not None
