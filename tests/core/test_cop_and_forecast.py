"""COP curves, the weather forecast and the house's load pattern."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from custom_components.heat_source_planner.const import DEFAULT_COP_DHW, DEFAULT_COP_HEATING
from custom_components.heat_source_planner.cop import CurveError, parse_curve
from custom_components.heat_source_planner.forecast import LoadProfile, parse_hourly, temperature_at

TZ = ZoneInfo("Europe/Bucharest")


def test_curve_interpolates_and_holds_at_the_ends():
    curve = parse_curve("10: 4.4, -10: 2.2; 0: 3.2")
    assert curve.at(0) == pytest.approx(3.2)
    assert curve.at(5) == pytest.approx(3.8)
    assert curve.at(-20) == pytest.approx(2.2)
    assert curve.at(30) == pytest.approx(4.4)
    assert curve.text() == "-10: 2.2, 0: 3.2, 10: 4.4"


@pytest.mark.parametrize("text", ["", "3.2", "a: 3", "0: 99", "99: 3", ", ,"])
def test_bad_curves_are_refused(text):
    with pytest.raises(CurveError):
        parse_curve(text)


def test_default_curves_are_valid():
    assert parse_curve(DEFAULT_COP_HEATING).at(5) == pytest.approx(3.8)
    assert parse_curve(DEFAULT_COP_DHW).at(5) == pytest.approx(2.9)


def test_hourly_forecast_is_read_per_hour():
    hourly = parse_hourly([
        {"datetime": "2026-11-28T10:00:00+00:00", "temperature": 4.5},
        {"datetime": "2026-11-28T11:00:00+00:00", "temperature": 6},
        {"datetime": "no time", "temperature": 1},
        {"datetime": "2026-11-28T12:00:00", "temperature": 1},  # no offset
        {"datetime": "2026-11-28T13:00:00+00:00", "temperature": True},
        "junk",
    ])
    assert len(hourly) == 2
    assert temperature_at(hourly, datetime(2026, 11, 28, 10, 45, tzinfo=timezone.utc)) == 4.5
    assert temperature_at(hourly, datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)) is None
    assert parse_hourly(None) == {}


def test_load_profile_by_hour_and_kind_of_day():
    # Two weeks of history: 2 kW at 12:00 local on weekdays, 1 kW otherwise.
    end = datetime(2026, 11, 27, 0, 0, tzinfo=TZ)  # a Friday
    hourly = {}
    t = end - timedelta(days=14)
    while t < end:
        local = t.astimezone(TZ)
        hourly[int(t.timestamp())] = 2.0 if local.weekday() < 5 and local.hour == 12 else 1.0
        t += timedelta(hours=1)
    profile = LoadProfile(hourly)
    assert profile.days_learned() == 14.0
    now = end.timestamp()
    friday_noon = datetime(2026, 11, 27, 12, 15, tzinfo=TZ)
    saturday_noon = datetime(2026, 11, 28, 12, 15, tzinfo=TZ)
    assert profile.expected_kw([friday_noon, saturday_noon], now, TZ) == [2.0, 1.0]
    assert not LoadProfile()
