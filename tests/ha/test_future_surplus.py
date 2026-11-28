"""The future surplus: solar forecast minus the house's usual load, the battery first."""

from datetime import datetime, timedelta

import pytest

from custom_components.heat_source_planner.forecast import LoadProfile

from .conftest import NOW, PLAN, set_outdoor, set_prices, setup, with_options


def _sunny_afternoon() -> list[tuple[float, float, float]]:
    """6 kWh in each hour from 13:00 to 15:00 local (a strong 6 kW)."""
    start = datetime.fromisoformat("2026-11-28T13:00:00+02:00")
    return [((start + timedelta(hours=h)).timestamp(), (start + timedelta(hours=h + 1)).timestamp(), 6.0) for h in range(2)]


def _flat_load(kw: float) -> LoadProfile:
    """Two weeks of history at a constant power."""
    end = datetime.fromisoformat("2026-11-28T00:00:00+02:00")
    hourly = {int((end - timedelta(hours=h)).timestamp()): kw for h in range(1, 14 * 24)}
    return LoadProfile(hourly)


async def _plan_with(hass, entry, freezer, **options):
    freezer.move_to(NOW)
    set_prices(hass, 1.49, 0.59)
    set_outdoor(hass, 5)
    with_options(hass, entry, house_power_entity="sensor.house", **options)
    await setup(hass, entry)
    await hass.async_block_till_done(wait_background_tasks=True)  # else the forecast refresh may overwrite ours
    coordinator = entry.runtime_data
    coordinator.solar_forecast = _sunny_afternoon()
    coordinator.load = _flat_load(2.0)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    return {r["start"]: r for r in hass.states.get(PLAN).attributes["plan"]}


async def test_forecast_surplus_drives_the_future(hass, sensors_entry, freezer):
    rows = await _plan_with(hass, sensors_entry, freezer)
    sunny = rows["2026-11-28T13:30:00+02:00"]
    assert sunny["surplus_kw"] == pytest.approx(4.0)  # 6 kW of sun, 2 kW of house
    assert sunny["source"] == "heat_pump" and sunny["reason"] == "solar_surplus"
    assert rows["2026-11-28T12:30:00+02:00"]["surplus_kw"] == 0.0
    assert rows["2026-11-28T12:30:00+02:00"]["source"] == "gas_boiler"


async def test_sun_counts_on_a_day_the_battery_fills_anyway(hass, sensors_entry, freezer):
    hass.states.async_set("sensor.soc", "80", {"unit_of_measurement": "%"})
    rows = await _plan_with(hass, sensors_entry, freezer, battery_soc_entity="sensor.soc", battery_capacity_kwh=15)
    # 12 kWh at 12:00, 2 kWh used by 13:00: 5 kWh of room, then 8 kWh of excess. It fills, so
    # the sun before it is full would only be exported later: it counts from 13:00.
    assert rows["2026-11-28T13:00:00+02:00"]["surplus_kw"] == pytest.approx(4.0)
    assert rows["2026-11-28T13:00:00+02:00"]["source"] == "heat_pump"


async def test_sun_is_kept_for_the_evening_when_the_battery_does_not_fill(hass, sensors_entry, freezer):
    hass.states.async_set("sensor.soc", "30", {"unit_of_measurement": "%"})
    rows = await _plan_with(hass, sensors_entry, freezer, battery_soc_entity="sensor.soc", battery_capacity_kwh=15)
    assert rows["2026-11-28T13:00:00+02:00"]["surplus_kw"] == 0.0
    assert rows["2026-11-28T14:45:00+02:00"]["surplus_kw"] == 0.0
    assert rows["2026-11-28T13:00:00+02:00"]["source"] == "gas_boiler"


async def test_charging_counts_as_surplus_now_when_the_battery_fills_today(hass, sensors_entry, freezer):
    hass.states.async_set("sensor.soc", "80", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.grid", "0", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.battery", "1500", {"unit_of_measurement": "W"})
    rows = await _plan_with(
        hass, sensors_entry, freezer, battery_soc_entity="sensor.soc", battery_capacity_kwh=15,
        grid_power_entity="sensor.grid", battery_power_entity="sensor.battery",
    )
    assert rows["2026-11-28T12:00:00+02:00"]["surplus_kw"] == pytest.approx(1.5)
    assert float(hass.states.get("sensor.heat_source_planner_surplus").state) == pytest.approx(1.5)


async def test_charging_is_not_surplus_when_the_battery_will_not_fill(hass, sensors_entry, freezer):
    hass.states.async_set("sensor.soc", "30", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.grid", "0", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.battery", "1500", {"unit_of_measurement": "W"})
    rows = await _plan_with(
        hass, sensors_entry, freezer, battery_soc_entity="sensor.soc", battery_capacity_kwh=15,
        grid_power_entity="sensor.grid", battery_power_entity="sensor.battery",
    )
    assert rows["2026-11-28T12:00:00+02:00"]["surplus_kw"] == 0.0


async def test_the_learned_load_leaves_out_the_heat_pump(hass, sensors_entry, freezer):
    from homeassistant.components.recorder.models import StatisticMeanType
    from homeassistant.components.recorder.statistics import async_import_statistics
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    freezer.move_to(NOW)
    end = dt_util.parse_datetime("2026-11-28T10:00:00+00:00")
    for entity, kw in (("sensor.house", 3.0), ("sensor.hp", 1.0)):
        meta = {
            "source": "recorder", "statistic_id": entity, "name": None, "unit_of_measurement": "kW",
            "has_mean": True, "mean_type": StatisticMeanType.ARITHMETIC, "has_sum": False, "unit_class": "power",
        }
        rows = [{"start": end - timedelta(hours=h), "mean": kw} for h in range(1, 72)]
        async_import_statistics(hass, meta, rows)
    await async_wait_recording_done(hass)
    set_prices(hass)
    set_outdoor(hass, 5)
    with_options(hass, sensors_entry, house_power_entity="sensor.house", heat_pump_power_entity="sensor.hp")
    await setup(hass, sensors_entry)
    await hass.async_block_till_done(wait_background_tasks=True)
    load = sensors_entry.runtime_data.load
    assert load.days_learned() >= 2
    assert set(load.hourly.values()) == {2.0}
