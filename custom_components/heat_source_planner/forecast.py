"""The outdoor temperature forecast for the plan, and power units. Plain Python.

The hourly forecast of a weather entity (the ``weather.get_forecasts`` action), one value per hour.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

HOUR = 3600

# Power units a sensor may use, as a factor to kW.
POWER_UNITS: dict[str, float] = {"W": 0.001, "kW": 1.0, "MW": 1000.0}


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
