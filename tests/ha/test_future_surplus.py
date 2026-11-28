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


async def test_the_battery_takes_the_forecast_surplus_first(hass, sensors_entry, freezer):
    hass.states.async_set("sensor.soc", "80", {"unit_of_measurement": "%"})
    rows = await _plan_with(hass, sensors_entry, freezer, battery_soc_entity="sensor.soc", battery_capacity_kwh=15)
    # 3 kWh of room; 1 kWh of excess per 15 minutes from 13:00: the first three fill it.
    assert rows["2026-11-28T13:00:00+02:00"]["surplus_kw"] == 0.0
    assert rows["2026-11-28T13:30:00+02:00"]["surplus_kw"] == 0.0
    assert rows["2026-11-28T13:45:00+02:00"]["surplus_kw"] == pytest.approx(4.0)
