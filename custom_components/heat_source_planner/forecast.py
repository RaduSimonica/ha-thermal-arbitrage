"""Forecasts for the plan: the house's load and the outdoor temperature. Plain Python.

* **House load:** learned from the recorder's hourly statistics of one sensor (the whole
  house, heat pump included). Per hour of the day, separately for weekdays and weekends,
  the average of the last four weeks is the forecast.
* **Outdoor temperature:** the hourly forecast of a weather entity (the
  ``weather.get_forecasts`` action), one value per hour.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone, tzinfo
from typing import Any

HOUR = 3600
KEEP_DAYS = 35  # statistics read
LEARN_DAYS = 28  # history used for the forecast

# Power units a sensor may use, as a factor to kW.
POWER_UNITS: dict[str, float] = {"W": 0.001, "kW": 1.0, "MW": 1000.0}


def _key(moment: datetime) -> tuple[bool, int]:
    """(is a weekend day, hour of the local day)."""
    return moment.weekday() >= 5, moment.hour


class LoadProfile:
    """What the house usually uses in each hour, from hourly mean power (kW)."""

    def __init__(self, hourly: dict[int, float] | None = None) -> None:
        self.hourly = hourly or {}  # start of the hour (epoch seconds) -> mean kW

    def __bool__(self) -> bool:
        return bool(self.hourly)

    def days_learned(self) -> float:
        return round(len(self.hourly) / 24, 1)

    def profile(self, now: float, tz: tzinfo) -> dict[tuple[bool, int], float]:
        oldest = now - LEARN_DAYS * 86400
        sums: dict[tuple[bool, int], list[float]] = {}
        for hour, kw in self.hourly.items():
            if oldest <= hour < now:
                local = datetime.fromtimestamp(hour, timezone.utc).astimezone(tz)
                sums.setdefault(_key(local), []).append(kw)
        return {k: sum(v) / len(v) for k, v in sums.items()}

    def expected_kw(self, starts: Iterable[datetime], now: float, tz: tzinfo) -> list[float | None]:
        """Expected power in the hour of each start: same kind of day first, else the other kind."""
        profile = self.profile(now, tz)
        out: list[float | None] = []
        for start in starts:
            weekend, hour = _key(start.astimezone(tz))
            value = profile.get((weekend, hour))
            out.append(value if value is not None else profile.get((not weekend, hour)))
        return out


def parse_hourly(forecast: Any) -> dict[int, float]:
    """{start of the hour (epoch seconds): °C} from a weather forecast list."""
    if not isinstance(forecast, list):
        return {}
    out: dict[int, float] = {}
    for row in forecast:
        if not isinstance(row, dict):
            continue
        temp, when = row.get("temperature"), row.get("datetime")
        if isinstance(temp, bool) or not isinstance(temp, (int, float)) or not isinstance(when, str):
            continue
        try:
            moment = datetime.fromisoformat(when)
        except ValueError:
            continue
        if moment.tzinfo is None:
            continue
        out[int(moment.timestamp() // HOUR * HOUR)] = float(temp)
    return out


def temperature_at(hourly: dict[int, float], moment: datetime) -> float | None:
    """The forecast for the hour that contains ``moment``."""
    return hourly.get(int(moment.timestamp() // HOUR * HOUR))
