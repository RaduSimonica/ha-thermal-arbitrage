"""What a bug report needs, in one download (Settings -> Devices & services -> three dots)."""

from __future__ import annotations

from collections import Counter
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.system_info import async_get_system_info
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from . import HeatSourceConfigEntry
from .sensor import plan_row


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HeatSourceConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    integration = await async_get_integration(hass, entry.domain)
    info = await async_get_system_info(hass)
    cfg = data.settings
    return {
        "integration_version": str(integration.version),
        "home_assistant": {"version": info.get("version"), "timezone": str(dt_util.get_default_time_zone())},
        "now": dt_util.now().isoformat(),
        "config": dict(entry.data),
        "options": dict(entry.options),
        "settings": {
            "gas_price": data.gas_price,
            "efficiency_heating": cfg.efficiency_heating,
            "cop_heating": cfg.cop_heating.text(),
            "min_run_heat_pump_min": cfg.min_run_heat_pump.total_seconds() / 60,
            "min_run_gas_min": cfg.min_run_gas.total_seconds() / 60,
            "margin_pct": cfg.margin_pct,
            "margin_abs": cfg.margin_abs,
        } if cfg else None,
        "running_now": data.current,
        "running_since": data.since.isoformat() if data.since else None,
        "unit": data.unit,
        "inputs": data.inputs,
        "control": {
            "enabled": coordinator.control_enabled,
            "mode": coordinator.mode,
            "prefer_heat_pump_pct": coordinator.prefer_pct,
            "state": coordinator.decision.state,
            "hold_until": coordinator.hold_until.isoformat() if coordinator.hold_until else None,
            "grid": {
                "lost": coordinator.grid.active,
                "lost_since": coordinator.grid.lost_since.isoformat() if coordinator.grid.lost_since else None,
                "back_since": coordinator.grid.back_since.isoformat() if coordinator.grid.back_since else None,
            },
            "heat_pump_error": _watch(coordinator.heat_pump_error),
            "backup_heater": _watch(coordinator.backup_heater),
            "actions": list(coordinator.actions),
        },
        "plan": {
            "intervals": len(data.steps),
            "sources": dict(Counter(s.source for s in data.steps)),
            "reasons": dict(Counter(s.reason for s in data.steps)),
            "first_rows": [plan_row(s) for s in data.steps[:8]],
        },
    }


def _watch(watch) -> dict[str, Any]:
    return {
        "active": watch.active,
        "since": watch.lost_since.isoformat() if watch.lost_since else None,
        "clear_since": watch.back_since.isoformat() if watch.back_since else None,
    }
