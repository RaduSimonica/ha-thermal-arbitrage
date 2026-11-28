"""Map config-entry options to the planner's settings."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Mapping

from .const import (
    CONF_COP_DHW,
    CONF_COP_HEATING,
    CONF_EFFICIENCY_DHW,
    CONF_EFFICIENCY_HEATING,
    CONF_GAS_PRICE,
    CONF_MARGIN_ABS,
    CONF_MARGIN_PCT,
    CONF_MIN_RUN_GAS,
    CONF_MIN_RUN_HEAT_PUMP,
    DEFAULTS,
)
from .cop import CopCurve, CurveError, parse_curve
from .planner import Settings


def get(options: Mapping[str, Any], key: str) -> Any:
    value = options.get(key)
    return DEFAULTS.get(key) if value in (None, "") else value


def curve(options: Mapping[str, Any], key: str) -> CopCurve:
    """The user's curve, or the default if it cannot be read (the form checks it first)."""
    try:
        return parse_curve(get(options, key))
    except CurveError:
        return parse_curve(DEFAULTS[key])


def planner_settings(options: Mapping[str, Any], gas_price: float | None = None) -> Settings:
    return Settings(
        gas_price=float(gas_price if gas_price is not None else get(options, CONF_GAS_PRICE)),
        efficiency_heating=max(float(get(options, CONF_EFFICIENCY_HEATING)), 1.0) / 100,
        efficiency_dhw=max(float(get(options, CONF_EFFICIENCY_DHW)), 1.0) / 100,
        cop_heating=curve(options, CONF_COP_HEATING),
        cop_dhw=curve(options, CONF_COP_DHW),
        min_run_heat_pump=timedelta(minutes=float(get(options, CONF_MIN_RUN_HEAT_PUMP))),
        min_run_gas=timedelta(minutes=float(get(options, CONF_MIN_RUN_GAS))),
        margin_pct=max(float(get(options, CONF_MARGIN_PCT)), 0.0),
        margin_abs=max(float(get(options, CONF_MARGIN_ABS)), 0.0),
    )
