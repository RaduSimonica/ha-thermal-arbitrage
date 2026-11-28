"""COP curves, the weather forecast and the house's load pattern."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from custom_components.heat_source_planner.const import DEFAULT_COP_DHW, DEFAULT_COP_HEATING
from custom_components.heat_source_planner.cop import CopModel, CurveError, parse_curve, usable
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


def test_a_measured_cop_scales_the_curve():
    curve = parse_curve("0: 3.2, 10: 4.4")
    model = CopModel(curve, measured=3.0, measured_at=5)  # the curve says 3.8 at 5 °C
    assert model.scale == pytest.approx(3.0 / 3.8)
    assert model.at(5) == pytest.approx(3.0)
    assert model.at(10) == pytest.approx(4.4 * 3.0 / 3.8)
    assert model.at(None) == 3.0  # no temperature: the measured value as it is


def test_without_a_measurement_the_curve_is_used_as_it_is():
    curve = parse_curve("0: 3.2, 10: 4.4")
    assert CopModel(curve).at(10) == pytest.approx(4.4)
    assert CopModel(curve).at(None) is None
    assert CopModel(curve, measured=3.0).at(10) == pytest.approx(4.4)  # measured, but not at a known temperature


def test_the_scale_is_bounded():
    curve = parse_curve("0: 3")
    assert CopModel(curve, measured=12, measured_at=0).scale == 2.0
    assert CopModel(curve, measured=0.6, measured_at=0).scale == 0.5


@pytest.mark.parametrize(("value", "expected"), [(3.1, 3.1), (0, None), (16.5, None), (None, None), (0.5, 0.5)])
def test_unbelievable_cop_readings_are_ignored(value, expected):
    assert usable(value) == expected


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
