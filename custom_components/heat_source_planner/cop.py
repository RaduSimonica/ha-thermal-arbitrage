"""COP of the heat pump as a function of the outdoor temperature, optionally fitted to a measured COP.

The curve is written as "outdoor °C: COP" pairs, for example
``-10: 2.2, 0: 3.2, 10: 4.4``. Between two points the COP is interpolated in a
straight line; outside the curve it stays at the first or last value (a heat pump
does not get better than its warmest point, and the coldest point is the safe guess).
Plain Python, no Home Assistant imports.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

MIN_COP = 0.5
MAX_COP = 15.0


class CurveError(ValueError):
    """The text is not a usable curve."""


@dataclass(frozen=True, slots=True)
class CopCurve:
    points: tuple[tuple[float, float], ...]  # (outdoor °C, COP), sorted by temperature

    def at(self, temperature: float) -> float:
        temps = [t for t, _ in self.points]
        idx = bisect_right(temps, temperature)
        if idx == 0:
            return self.points[0][1]
        if idx == len(self.points):
            return self.points[-1][1]
        (t0, c0), (t1, c1) = self.points[idx - 1], self.points[idx]
        return c0 + (c1 - c0) * (temperature - t0) / (t1 - t0)

    def text(self) -> str:
        return ", ".join(f"{_fmt(t)}: {_fmt(c)}" for t, c in self.points)


MIN_SCALE = 0.5  # a measured COP may move the curve by at most a factor of 2 either way
MAX_SCALE = 2.0


def usable(value: float | None) -> float | None:
    """A COP reading, or None if it is missing or not believable (0 at midnight, a start-up spike)."""
    return value if value is not None and MIN_COP <= value <= MAX_COP else None


@dataclass(frozen=True, slots=True)
class CopModel:
    """The curve, scaled so that it passes through a measured COP.

    With a measured COP of 3.13 at 4 °C where the curve says 3.6, every temperature gets
    3.13 / 3.6 of the curve: the shape comes from the curve, the level from the heat pump.
    Without a temperature only the measured value is known, so it is used as it is.
    """

    curve: CopCurve
    measured: float | None = None
    measured_at: float | None = None  # outdoor °C when it was measured

    @property
    def scale(self) -> float:
        if self.measured is None or self.measured_at is None:
            return 1.0
        return min(max(self.measured / self.curve.at(self.measured_at), MIN_SCALE), MAX_SCALE)

    def at(self, temperature: float | None) -> float | None:
        if temperature is None:
            return self.measured
        return self.curve.at(temperature) * self.scale


def _fmt(value: float) -> str:
    return f"{value:g}"


def parse_curve(text: str) -> CopCurve:
    """Read "outdoor °C: COP" pairs separated by commas or semicolons."""
    if not isinstance(text, str) or not text.strip():
        raise CurveError("empty")
    points: dict[float, float] = {}
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise CurveError(f"'{part}' is not 'temperature: COP'")
        left, right = part.split(":", 1)
        try:
            temp, cop = float(left), float(right)
        except ValueError as err:
            raise CurveError(f"'{part}' is not two numbers") from err
        if not -50 <= temp <= 50:
            raise CurveError(f"{temp} °C is out of range")
        if not MIN_COP <= cop <= MAX_COP:
            raise CurveError(f"COP {cop} is out of range")
        points[temp] = cop
    if not points:
        raise CurveError("empty")
    return CopCurve(tuple(sorted(points.items())))
