"""COP of the heat pump as a function of the outdoor temperature, optionally fitted to a measured COP.

The curve is written as "outdoor °C: COP" pairs, for example
``-10: 2.2, 0: 3.2, 10: 4.4``. Between two points the COP is interpolated in a
straight line; outside the curve it stays at the first or last value (a heat pump
does not get better than its warmest point, and the coldest point is the safe guess).
Plain Python, no Home Assistant imports.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta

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


WARM_UP = timedelta(minutes=15)  # after a start the COP is low: not what a kWh of heat costs
WINDOW = timedelta(hours=3)  # of running, not of clock time
NEEDED = timedelta(minutes=30)  # less than this says too little: the curve is used
MAX_AGE = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class CopSpan:
    """The COP held this value from start to end."""

    start: datetime
    end: datetime
    cop: float
    temperature: float | None  # outdoor °C


class CopHistory:
    """The typical COP of the heat pump while it runs: the median over its last hours of running.

    A live COP falls to 1 or 2 whenever the heat pump starts, stops or slows down. Taken as it is,
    one such reading sends the house to gas, and the next start does it again.
    """

    def __init__(self) -> None:
        self.spans: deque[CopSpan] = deque()
        self._running_since: datetime | None = None
        self._last: tuple[datetime, float, float | None] | None = None

    def observe(self, reading: float | None, temperature: float | None, now: datetime) -> None:
        """A new reading (None or not believable: the heat pump does not run). The last one held until now."""
        if self._last is not None and self._running_since is not None:
            since, cop, temp = self._last
            start = max(since, self._running_since + WARM_UP)
            if now > start:
                previous = self.spans[-1] if self.spans else None
                if previous and (previous.end, previous.cop, previous.temperature) == (start, cop, temp):
                    self.spans[-1] = CopSpan(previous.start, now, cop, temp)
                else:
                    self.spans.append(CopSpan(start, now, cop, temp))
        reading = usable(reading)
        if reading is None:
            self._running_since = self._last = None
        else:
            if self._running_since is None:
                self._running_since = now
            self._last = (now, reading, temperature)
        self._trim(now)

    def _trim(self, now: datetime) -> None:
        while self.spans and now - self.spans[0].end > MAX_AGE:
            self.spans.popleft()
        extra = self.duration - WINDOW
        while extra > timedelta():
            first = self.spans.popleft()
            length = first.end - first.start
            if length > extra:  # only a part of it is too much
                self.spans.appendleft(CopSpan(first.start + extra, first.end, first.cop, first.temperature))
            extra -= length

    @property
    def duration(self) -> timedelta:
        return sum((s.end - s.start for s in self.spans), timedelta())

    def typical(self, curve: CopCurve, temperature: float | None) -> float | None:
        """The median COP, each reading moved along the curve to this temperature. None: not enough yet."""
        total = self.duration
        if total < NEEDED:
            return None
        weighed = []
        for s in self.spans:
            cop = s.cop
            if temperature is not None and s.temperature is not None:
                cop *= curve.at(temperature) / curve.at(s.temperature)
            weighed.append((cop, s.end - s.start))
        weighed.sort(key=lambda w: w[0])
        passed = timedelta()
        for cop, length in weighed:
            passed += length
            if passed * 2 >= total:
                return cop
        return None

    def summary(self, curve: CopCurve) -> CopSpan | None:
        """The history as one span, to keep through a restart."""
        if not self.spans:
            return None
        last = self.spans[-1]
        cop = self.typical(curve, last.temperature)
        return None if cop is None else CopSpan(last.end - NEEDED, last.end, cop, last.temperature)

    def restore(self, kept: CopSpan, now: datetime) -> None:
        if kept.end <= now:
            self.spans.appendleft(kept)
            self._trim(now)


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
