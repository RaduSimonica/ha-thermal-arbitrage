"""COP curves, the weather forecast and the house's load pattern."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from custom_components.heat_source_planner.const import DEFAULT_COP_HEATING
from custom_components.heat_source_planner.cop import (
    CopHistory,
    CopModel,
    CopSpan,
    CurveError,
    parse_curve,
    usable,
)
from custom_components.heat_source_planner.forecast import parse_hourly, temperature_at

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


T0 = datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)
CURVE = parse_curve("0: 3, 10: 4")


def _history(*readings: tuple[float, float | None], temp: float | None = 0) -> CopHistory:
    """Readings as (minutes after T0, COP)."""
    history = CopHistory()
    for minute, cop in readings:
        history.observe(cop, temp, T0 + timedelta(minutes=minute))
    return history


def test_the_first_minutes_after_a_start_do_not_count():
    history = _history((0, 0), (2, 0.69), (10, 1.66), (17, 4.0), (46, 4.0))
    assert history.typical(CURVE, 0) is None  # 29 minutes after the warm-up: too little to go by
    history.observe(4.0, 0, T0 + timedelta(minutes=47))
    assert history.typical(CURVE, 0) == 4.0


def test_dips_do_not_move_the_typical_cop_and_a_stop_starts_a_new_warm_up():
    history = _history((0, 4.0), (75, 1.6), (80, 0), (90, 0.7), (100, 1.7), (104, 0), (200, 0))
    assert history.typical(CURVE, 0) == 4.0  # known also while the heat pump is off
    assert history.duration == timedelta(minutes=65)  # an hour at 4.0, five minutes at 1.6, no warm-up


def test_the_typical_cop_follows_a_lasting_change():
    history = _history((0, 4.0), (195, 3.0), (280, 3.0))
    assert history.typical(CURVE, 0) == 4.0
    history.observe(3.0, 0, T0 + timedelta(minutes=290))  # more than half of the last three hours
    assert history.typical(CURVE, 0) == 3.0


def test_the_typical_cop_moves_with_the_temperature():
    history = _history((0, 3.6), (60, 3.6))
    assert history.typical(CURVE, 10) == pytest.approx(3.6 * 4 / 3)
    assert history.typical(CURVE, None) == 3.6


def test_old_readings_are_forgotten():
    history = _history((0, 4.0), (60, 0))
    history.observe(None, 0, T0 + timedelta(hours=24))
    assert history.typical(CURVE, 0) == 4.0
    history.observe(None, 0, T0 + timedelta(hours=26))
    assert history.typical(CURVE, 0) is None


def test_the_typical_cop_survives_as_a_summary():
    kept = _history((0, 4.0), (60, 0)).summary(CURVE)
    assert kept == CopSpan(T0 + timedelta(minutes=30), T0 + timedelta(minutes=60), 4.0, 0)
    fresh = CopHistory()
    fresh.restore(kept, T0 + timedelta(minutes=70))
    assert fresh.typical(CURVE, 0) == 4.0
    assert fresh.summary(CURVE) == kept  # keeping it again does not make it younger
    assert CopHistory().summary(CURVE) is None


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
