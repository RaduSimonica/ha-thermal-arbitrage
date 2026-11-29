"""Heat Source Planner: heat with the heat pump or the gas boiler, whichever is cheaper."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN, ISSUE_NO_COP_INPUT
from .coordinator import HeatSourceCoordinator

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.NUMBER, Platform.SELECT, Platform.SWITCH]

type HeatSourceConfigEntry = ConfigEntry[HeatSourceCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: HeatSourceConfigEntry) -> bool:
    coordinator = HeatSourceCoordinator(hass, entry)
    entry.runtime_data = coordinator
    await coordinator.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: HeatSourceConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: HeatSourceConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: HeatSourceConfigEntry) -> None:
    ir.async_delete_issue(hass, DOMAIN, ISSUE_NO_COP_INPUT)
