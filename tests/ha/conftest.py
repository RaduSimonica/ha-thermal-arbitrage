"""Shared fixtures: price sources, sensors and a weather forecast."""

from datetime import datetime, timedelta

import pytest
from homeassistant.core import HomeAssistant, SupportsResponse
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.heat_source_planner.const import DOMAIN

SERIES = "sensor.prices"
BUY = "sensor.buy"
SELL = "sensor.sell"
OUTDOOR = "sensor.outdoor"
SOLAR = "sensor.solar"
SWITCH = "switch.heat_source"
WEATHER = "weather.home"

NOW = "2026-11-28 12:00:30+02:00"  # a Saturday, Europe/Bucharest (EET, UTC+2)

# Short minimum run times, so that a test need not wait for hours (the defaults have their own test).
SHORT_RUNS = {"min_run_heat_pump_min": 30, "min_run_gas_boiler_min": 15}

RECOMMENDED = "sensor.heat_source_planner_recommended_source"
PLAN = "sensor.heat_source_planner_plan"


@pytest.fixture(autouse=True)
async def _setup(recorder_mock, enable_custom_integrations, hass: HomeAssistant):
    """The recorder must exist before hass (the integration depends on it)."""
    await hass.config.async_set_time_zone("Europe/Bucharest")
    hass.config.currency = "RON"


def series(first: str = "2026-11-28T12:00:00+02:00", hours: int = 36, buy: float = 1.3138, sell: float = 0.9) -> list[dict]:
    start = datetime.fromisoformat(first)
    out = []
    for i in range(hours * 4):
        s = start + timedelta(minutes=15 * i)
        out.append({"start": s.isoformat(), "end": (s + timedelta(minutes=15)).isoformat(), "buy": buy, "sell": sell})
    return out


def publish_series(hass: HomeAssistant, rows: list[dict]) -> None:
    hass.states.async_set(SERIES, str(len(rows)), {"unit": "RON/kWh", "prices": rows})


def set_prices(hass: HomeAssistant, buy: float = 1.49, sell: float = 0.59) -> None:
    hass.states.async_set(BUY, str(buy), {"unit_of_measurement": "RON/kWh"})
    hass.states.async_set(SELL, str(sell), {"unit_of_measurement": "RON/kWh"})


def set_power(hass: HomeAssistant, entity: str, watts: float) -> None:
    hass.states.async_set(entity, str(watts), {"unit_of_measurement": "W"})


def set_outdoor(hass: HomeAssistant, celsius: float) -> None:
    hass.states.async_set(OUTDOOR, str(celsius), {"unit_of_measurement": "°C"})


def fake_weather(hass: HomeAssistant, temps: dict[str, float]) -> None:
    """A weather.get_forecasts action that returns an hourly forecast."""
    hass.states.async_set(WEATHER, "cloudy", {"temperature": 5})

    async def handler(call):
        forecast = [{"datetime": k, "temperature": v} for k, v in temps.items()]
        return {WEATHER: {"forecast": forecast}}

    hass.services.async_register("weather", "get_forecasts", handler, supports_response=SupportsResponse.ONLY)


@pytest.fixture
def sensors_entry(hass: HomeAssistant):
    e = MockConfigEntry(
        domain=DOMAIN,
        data={"price_source": "sensors", "buy_price_entity": BUY, "sell_price_entity": SELL},
        options={"outdoor_temperature_entity": OUTDOOR} | SHORT_RUNS,
    )
    e.add_to_hass(hass)
    return e


@pytest.fixture
def series_entry(hass: HomeAssistant):
    e = MockConfigEntry(
        domain=DOMAIN,
        data={"price_source": "series", "price_entity": SERIES},
        options={"outdoor_temperature_entity": OUTDOOR} | SHORT_RUNS,
    )
    e.add_to_hass(hass)
    return e


async def setup(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def with_options(hass: HomeAssistant, entry, **options) -> None:
    hass.config_entries.async_update_entry(entry, options=dict(entry.options) | options)
