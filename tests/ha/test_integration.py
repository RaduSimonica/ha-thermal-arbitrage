"""The integration against a real Home Assistant test instance."""

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import (
    NOW,
    PLAN,
    RECOMMENDED,
    SOLAR,
    SWITCH,
    fake_weather,
    publish_series,
    series,
    set_outdoor,
    set_power,
    set_prices,
    setup,
    with_options,
)


def value(hass: HomeAssistant, entity: str) -> float:
    return float(hass.states.get(entity).state)


async def test_fixed_prices_choose_gas(hass: HomeAssistant, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)
    await setup(hass, sensors_entry)

    state = hass.states.get(RECOMMENDED)
    assert state.state == "gas_boiler" and state.attributes["reason"] == "cheaper"
    assert value(hass, "sensor.heat_source_planner_gas_boiler_heat_cost") == pytest.approx(0.317 / 0.95, abs=1e-4)
    assert value(hass, "sensor.heat_source_planner_heat_pump_heat_cost") == pytest.approx(1.49 / 3.8, abs=1e-4)
    assert value(hass, "sensor.heat_source_planner_cop") == pytest.approx(3.8)
    assert value(hass, "sensor.heat_source_planner_break_even_cop") == pytest.approx(1.49 / (0.317 / 0.95), abs=0.01)
    cost = hass.states.get("sensor.heat_source_planner_gas_boiler_heat_cost")
    assert cost.attributes["unit_of_measurement"] == "RON/kWh"
    assert hass.states.get("binary_sensor.heat_source_planner_heat_pump_preferred").state == "off"


async def test_plan_covers_the_rest_of_today_and_tomorrow(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass)
    set_outdoor(hass, 5)
    await setup(hass, sensors_entry)
    rows = hass.states.get(PLAN).attributes["plan"]
    assert rows[0]["start"] == "2026-11-28T12:00:00+02:00"
    assert rows[-1]["end"] == "2026-11-30T00:00:00+02:00"
    assert len(rows) == 12 * 4 + 24 * 4
    assert {r["source"] for r in rows} == {"gas_boiler"}
    assert hass.states.get(PLAN).state == "0"  # no switches planned
    assert hass.states.get(PLAN).attributes["unit"] == "RON/kWh"


async def test_sun_and_a_good_cop_choose_the_heat_pump(hass: HomeAssistant, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.3138, 0.9)
    set_outdoor(hass, 5)  # COP 3.8 from the default curve
    set_power(hass, SOLAR, 2500)
    with_options(hass, sensors_entry, solar_power_entity=SOLAR)
    await setup(hass, sensors_entry)
    state = hass.states.get(RECOMMENDED)
    assert state.state == "heat_pump" and state.attributes["reason"] == "sun" and state.attributes["sun"] is True
    assert value(hass, "sensor.heat_source_planner_electricity_price") == pytest.approx(1.3138)  # the buy price
    # The sun is measured now, never forecast: the future has none.
    rows = hass.states.get(PLAN).attributes["plan"]
    assert rows[0]["sun"] is True and rows[1]["sun"] is False


async def test_the_sun_starts_at_2_kw_and_a_cloud_does_not_end_it(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.3138, 0.9)
    set_outdoor(hass, 5)
    set_power(hass, SOLAR, 1500)  # under the default 2 kW
    with_options(hass, sensors_entry, solar_power_entity=SOLAR)
    await setup(hass, sensors_entry)
    coordinator = sensors_entry.runtime_data
    attrs = lambda: hass.states.get(RECOMMENDED).attributes  # noqa: E731
    assert hass.states.get(RECOMMENDED).state == "gas_boiler" and attrs()["sun"] is False
    for watts, sun in ((2500, True), (1600, True), (1400, False), (1900, False)):
        set_power(hass, SOLAR, watts)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert attrs()["sun"] is sun, watts


async def test_the_prefer_number_changes_the_choice_and_survives_a_restart(hass, sensors_entry, freezer):
    from homeassistant.core import State
    from pytest_homeassistant_custom_component.common import mock_restore_cache

    prefer = "number.heat_source_planner_prefer_heat_pump_up_to"
    mock_restore_cache(hass, [State(prefer, "20")])
    freezer.move_to(NOW)
    set_prices(hass, 1.3138, 0.9)
    set_outdoor(hass, 5)  # COP 3.8: 0.346 against gas 0.334, 3.6 % dearer
    await setup(hass, sensors_entry)
    assert float(hass.states.get(prefer).state) == 20
    state = hass.states.get(RECOMMENDED)
    assert state.state == "heat_pump" and state.attributes["reason"] == "preferred"
    await hass.services.async_call("number", "set_value", {"entity_id": prefer, "value": 0}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(RECOMMENDED).state == "gas_boiler"


async def test_switch_tells_what_runs_and_the_minimum_run_time_holds(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)
    hass.states.async_set(SWITCH, "on")  # the heat pump, switched on just now
    with_options(hass, sensors_entry, heat_source_switch=SWITCH)
    await setup(hass, sensors_entry)
    state = hass.states.get(RECOMMENDED)
    assert state.attributes["running_now"] == "heat_pump"
    assert state.state == "heat_pump" and state.attributes["reason"] == "min_run_time"
    nxt = hass.states.get("sensor.heat_source_planner_next_change")
    assert nxt.attributes["source"] == "gas_boiler"
    # It started at 12:00:30 and must run 30 minutes: 12:30 is too early, 12:45 is the first chance.
    assert nxt.state == "2026-11-28T10:45:00+00:00"
    assert hass.states.get(PLAN).state == "1"


async def test_switch_on_can_mean_the_gas_boiler(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass)
    set_outdoor(hass, 5)
    hass.states.async_set(SWITCH, "on")
    with_options(hass, sensors_entry, heat_source_switch=SWITCH, switch_on_means="gas_boiler")
    await setup(hass, sensors_entry)
    assert hass.states.get(RECOMMENDED).attributes["running_now"] == "gas_boiler"


async def test_price_series_and_weather_forecast(hass, series_entry, freezer):
    freezer.move_to(NOW)
    rows = series(buy=1.3138, sell=0.9)
    for row in rows[8:16]:  # 14:00-16:00 local: very cheap electricity
        row["buy"] = 0.3
    publish_series(hass, rows)
    set_outdoor(hass, 5)
    fake_weather(hass, {"2026-11-28T14:00:00+02:00": 12.0, "2026-11-28T15:00:00+02:00": 12.0})
    with_options(hass, series_entry, weather_entity="weather.home")
    await setup(hass, series_entry)

    plan = hass.states.get(PLAN).attributes["plan"]
    assert len(plan) == len(rows)
    assert plan[0]["source"] == "gas_boiler"
    by_start = {r["start"]: r for r in plan}
    cheap = by_start["2026-11-28T14:00:00+02:00"]
    assert cheap["source"] == "heat_pump" and cheap["outdoor_temp"] == 12.0
    assert cheap["cop"] == pytest.approx(4.64)  # 12 °C on the default curve
    # Without a forecast for the hour, the outdoor temperature of now is used.
    assert by_start["2026-11-28T17:00:00+02:00"]["outdoor_temp"] == 5.0
    # Back at 1.3138 the heat pump costs 0.346 against gas 0.334: gas is cheaper again, and the
    # margin applies only to going to the heat pump, so gas returns (the heat pump ran its 30 min).
    after = by_start["2026-11-28T16:00:00+02:00"]
    assert after["source"] == "gas_boiler" and after["reason"] == "cheaper"
    assert hass.states.get(PLAN).state == "2"


async def test_series_change_replans(hass, series_entry, freezer):
    freezer.move_to(NOW)
    publish_series(hass, series(buy=1.3138))
    set_outdoor(hass, 5)
    await setup(hass, series_entry)
    assert hass.states.get(RECOMMENDED).state == "gas_boiler"
    publish_series(hass, series(buy=0.5))
    await hass.async_block_till_done()
    assert hass.states.get(RECOMMENDED).state == "heat_pump"


async def test_the_quarter_hour_tick_moves_the_plan(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass)
    set_outdoor(hass, 5)
    await setup(hass, sensors_entry)
    freezer.move_to("2026-11-28 12:15:03+02:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(PLAN).attributes["plan"][0]["start"] == "2026-11-28T12:15:00+02:00"


async def test_entities_of_earlier_versions_are_removed(hass, sensors_entry, freezer):
    from homeassistant.helpers import entity_registry as er

    from custom_components.heat_source_planner.const import DOMAIN

    registry = er.async_get(hass)
    old = registry.async_get_or_create("sensor", DOMAIN, f"{sensors_entry.entry_id}_surplus", config_entry=sensors_entry)
    keep = registry.async_get_or_create(
        "sensor", DOMAIN, f"{sensors_entry.entry_id}_cheaper_by", config_entry=sensors_entry
    )
    freezer.move_to(NOW)
    set_prices(hass)
    set_outdoor(hass, 5)
    await setup(hass, sensors_entry)
    assert registry.async_get(old.entity_id) is None
    assert registry.async_get(keep.entity_id) is not None


async def test_cheaper_by_sensors(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)  # COP 3.8
    await setup(hass, sensors_entry)
    state = hass.states.get("sensor.heat_source_planner_cheaper_by")
    hp, gas = 1.49 / 3.8, 0.317 / 0.95
    assert state.attributes["source"] == "gas_boiler" and state.attributes["icon"] == "mdi:fire"
    assert float(state.state) == pytest.approx((hp - gas) / hp * 100, abs=0.05)
    row = hass.states.get(PLAN).attributes["plan"][0]
    assert row["cheaper"] == "gas_boiler" and row["cheaper_by"] == pytest.approx((hp - gas) / hp * 100, abs=0.05)


async def test_no_temperature_means_no_recommendation_but_the_gas_cost(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass)
    await setup(hass, sensors_entry)  # no outdoor sensor value, no weather
    state = hass.states.get(RECOMMENDED)
    assert state.state == "unknown"
    assert state.attributes["reason"] == "no_data"
    assert state.attributes["missing"] == ["cop"]
    assert value(hass, "sensor.heat_source_planner_gas_boiler_heat_cost") == pytest.approx(0.317 / 0.95, abs=1e-4)
    assert hass.states.get("sensor.heat_source_planner_heat_pump_heat_cost").state == "unknown"


async def _minutes(hass, freezer, minutes: int) -> None:
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_a_measured_cop_works_without_any_temperature(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    hass.states.async_set("sensor.cop", "5.0")
    hass.config_entries.async_update_entry(sensors_entry, options={"cop_heating_entity": "sensor.cop"})
    await setup(hass, sensors_entry)
    assert hass.states.get(RECOMMENDED).attributes["missing"] == ["cop"]  # one reading says too little
    await _minutes(hass, freezer, 45)
    assert value(hass, "sensor.heat_source_planner_cop") == 5.0
    assert value(hass, "sensor.heat_source_planner_heat_pump_heat_cost") == pytest.approx(1.49 / 5.0, abs=1e-4)
    assert hass.states.get(RECOMMENDED).state == "heat_pump"
    rows = hass.states.get(PLAN).attributes["plan"]
    assert all(r["cop"] == 5.0 for r in rows)  # no temperature anywhere: the measured value throughout


async def test_a_measured_cop_scales_the_curve_for_the_coming_hours(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass)
    set_outdoor(hass, 5)  # the default curve: 3.8 at 5 °C, 4.4 at 10 °C
    fake_weather(hass, {"2026-11-28T12:00:00+02:00": 5, "2026-11-28T16:00:00+02:00": 10})
    hass.states.async_set("sensor.cop", "3.04")  # 80 % of the curve
    with_options(hass, sensors_entry, weather_entity="weather.home", cop_heating_entity="sensor.cop")
    await setup(hass, sensors_entry)
    assert value(hass, "sensor.heat_source_planner_cop") == pytest.approx(3.8)  # the curve until it is known
    await _minutes(hass, freezer, 45)
    rows = {r["start"]: r for r in hass.states.get(PLAN).attributes["plan"]}
    assert rows["2026-11-28T12:45:00+02:00"]["cop"] == 3.04
    assert rows["2026-11-28T16:00:00+02:00"]["cop"] == pytest.approx(4.4 * 0.8, abs=0.01)


async def test_a_start_of_the_heat_pump_does_not_send_the_house_to_gas(hass, sensors_entry, freezer):
    """Real readings of 24 December 2026: each start read as a COP of 0.7 to 2, and the plan went to gas."""
    freezer.move_to(NOW)
    set_prices(hass, 1.2271, 0.59)
    set_outdoor(hass, 6)  # the curve: 3.92, so 0.313 against gas 0.334
    hass.states.async_set(SWITCH, "on")
    hass.states.async_set("sensor.cop", "4.2")
    with_options(hass, sensors_entry, heat_source_switch=SWITCH, cop_heating_entity="sensor.cop")
    await setup(hass, sensors_entry)
    await _minutes(hass, freezer, 60)
    assert value(hass, "sensor.heat_source_planner_cop") == 4.2
    hass.states.async_set("sensor.cop", "unavailable")
    await _minutes(hass, freezer, 30)
    for reading in ("0", "0.69", "1.69", "1.66", "2.01", "1.66", "1.19", "0.0", "unavailable"):
        hass.states.async_set("sensor.cop", reading)
        await _minutes(hass, freezer, 2)
        await sensors_entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(RECOMMENDED).state == "heat_pump", reading
        assert value(hass, "sensor.heat_source_planner_cop") == 4.2, reading


async def test_the_default_minimum_run_times(hass, sensors_entry):
    from custom_components.heat_source_planner.settings import planner_settings

    defaults = planner_settings({})
    assert defaults.min_run_heat_pump == timedelta(hours=2) and defaults.min_run_gas == timedelta(hours=1)


async def test_an_unbelievable_cop_reading_falls_back_to_the_curve(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass)
    set_outdoor(hass, 5)
    hass.states.async_set("sensor.cop", "0")  # a daily COP just after midnight
    with_options(hass, sensors_entry, cop_heating_entity="sensor.cop")
    await setup(hass, sensors_entry)
    assert value(hass, "sensor.heat_source_planner_cop") == pytest.approx(3.8)


async def test_a_repair_issue_says_when_nothing_can_give_a_cop(hass, sensors_entry, freezer):
    from homeassistant.helpers import issue_registry as ir

    freezer.move_to(NOW)
    set_prices(hass)
    hass.config_entries.async_update_entry(sensors_entry, options={})
    await setup(hass, sensors_entry)
    assert ir.async_get(hass).async_get_issue("heat_source_planner", "no_cop_input")
    with_options(hass, sensors_entry, outdoor_temperature_entity="sensor.outdoor")
    await hass.async_block_till_done()  # the change reloads the entry
    assert ir.async_get(hass).async_get_issue("heat_source_planner", "no_cop_input") is None


async def test_gas_price_sensor_replaces_the_number(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)
    hass.states.async_set("input_number.gas", "0.6")
    with_options(hass, sensors_entry, gas_price_entity="input_number.gas")
    await setup(hass, sensors_entry)
    assert value(hass, "sensor.heat_source_planner_gas_boiler_heat_cost") == pytest.approx(0.6 / 0.95, abs=1e-4)
    assert hass.states.get(RECOMMENDED).state == "heat_pump"


async def test_diagnostics(hass, sensors_entry, freezer):
    from custom_components.heat_source_planner.diagnostics import async_get_config_entry_diagnostics

    freezer.move_to(NOW)
    set_prices(hass)
    set_outdoor(hass, 5)
    await setup(hass, sensors_entry)
    diag = await async_get_config_entry_diagnostics(hass, sensors_entry)
    assert diag["settings"]["gas_price"] == 0.317
    assert diag["plan"]["intervals"] > 0
    assert diag["inputs"]["outdoor_temperature"] == 5.0


async def test_unload(hass, sensors_entry, freezer):
    freezer.move_to(NOW)
    set_prices(hass)
    set_outdoor(hass, 5)
    await setup(hass, sensors_entry)
    assert await hass.config_entries.async_unload(sensors_entry.entry_id)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
