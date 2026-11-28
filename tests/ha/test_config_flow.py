"""Config and options flow."""

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType

from custom_components.heat_source_planner.const import DEFAULT_COP_DHW, DEFAULT_COP_HEATING, DOMAIN

from .conftest import BUY, GRID, OUTDOOR, SELL, SERIES, publish_series, series, set_prices, setup

HEAT = {
    "gas_price": 0.317,
    "boiler_efficiency_heating_pct": 95,
    "boiler_efficiency_dhw_pct": 85,
    "cop_curve_heating": DEFAULT_COP_HEATING,
    "cop_curve_dhw": DEFAULT_COP_DHW,
    "heat_pump_power_kw": 1.5,
}


async def _start(hass, choice: str):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.MENU and result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": choice})


async def test_user_flow_with_price_sensors(hass):
    set_prices(hass)
    result = await _start(hass, "source_sensors")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"buy_price_entity": BUY, "sell_price_entity": SELL}
    )
    assert result["step_id"] == "heat"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], HEAT | {"cop_curve_heating": "0:3 ,10: 4"})
    assert result["step_id"] == "sensors"  # the setup goes on to the sensors
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"switch_on_means": "heat_pump", "outdoor_temperature_entity": OUTDOOR, "cop_heating_entity": "sensor.cop"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"price_source": "sensors", "buy_price_entity": BUY, "sell_price_entity": SELL}
    assert result["options"]["cop_curve_heating"] == "0: 3, 10: 4"  # stored tidy
    assert result["options"]["outdoor_temperature_entity"] == OUTDOOR
    assert result["options"]["cop_heating_entity"] == "sensor.cop"


async def test_user_flow_with_a_series(hass):
    publish_series(hass, series())
    result = await _start(hass, "source_series")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"price_entity": SERIES})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], HEAT)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"switch_on_means": "heat_pump"})
    assert result["type"] is FlowResultType.CREATE_ENTRY  # every sensor may stay empty
    assert result["data"] == {"price_source": "series", "price_entity": SERIES}


@pytest.mark.parametrize("attrs", [None, {}, {"prices": []}, {"prices": "x"}])
async def test_series_without_prices_is_refused(hass, attrs):
    if attrs is not None:
        hass.states.async_set(SERIES, "unknown", attrs)
    result = await _start(hass, "source_series")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"price_entity": SERIES})
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "no_prices"}


async def test_a_single_price_on_the_series_page_points_to_price_sensors(hass):
    set_prices(hass)
    result = await _start(hass, "source_series")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"price_entity": BUY})
    assert result["errors"] == {"base": "not_a_series"}


async def test_price_sensor_without_a_number_is_refused(hass):
    hass.states.async_set(BUY, "unavailable")
    result = await _start(hass, "source_sensors")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"buy_price_entity": BUY})
    assert result["errors"] == {"base": "no_price"}


async def test_bad_cop_curve_is_refused(hass):
    set_prices(hass)
    result = await _start(hass, "source_sensors")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"buy_price_entity": BUY})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], HEAT | {"cop_curve_dhw": "warm: 3"})
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"cop_curve_dhw": "bad_curve"}


async def test_options_pages_save_only_at_the_end(hass, sensors_entry):
    set_prices(hass)
    await setup(hass, sensors_entry)
    flow = await hass.config_entries.options.async_init(sensors_entry.entry_id)
    assert flow["type"] is FlowResultType.MENU
    menu = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "sensors"})
    assert menu["step_id"] == "sensors"
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"switch_on_means": "heat_pump", "grid_power_entity": GRID, "grid_power_flip": False}
    )
    assert result["type"] is FlowResultType.MENU
    assert "grid_power_entity" not in sensors_entry.options  # not saved yet
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "behaviour"})
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {"min_run_heat_pump_min": 45, "min_run_gas_boiler_min": 20, "margin_pct": 5, "margin_abs": 0.01},
    )
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "finish"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    opts = sensors_entry.options
    assert opts["grid_power_entity"] == GRID
    assert OUTDOOR not in opts.values()  # emptied on the sensors page: cleared
    assert opts["min_run_heat_pump_min"] == 45


async def test_options_can_switch_to_a_series(hass, sensors_entry):
    set_prices(hass)
    publish_series(hass, series())
    await setup(hass, sensors_entry)
    flow = await hass.config_entries.options.async_init(sensors_entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "source"})
    await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "source_series"})
    await hass.config_entries.options.async_configure(flow["flow_id"], {"price_entity": SERIES})
    await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "finish"})
    await hass.async_block_till_done()
    assert sensors_entry.data == {"price_source": "series", "price_entity": SERIES}


async def test_options_heat_page_rejects_a_bad_curve(hass, sensors_entry):
    set_prices(hass)
    await setup(hass, sensors_entry)
    flow = await hass.config_entries.options.async_init(sensors_entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "heat"})
    result = await hass.config_entries.options.async_configure(flow["flow_id"], HEAT | {"cop_curve_heating": "x"})
    assert result["errors"] == {"cop_curve_heating": "bad_curve"}
