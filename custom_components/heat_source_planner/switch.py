"""Switch: let the integration set the heat source (off by default: advice only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.util import dt as dt_util

from . import HeatSourceConfigEntry
from .coordinator import HeatSourceCoordinator
from .cop import CopSpan, usable
from .entity import HeatSourceEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatSourceConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([ControlSwitch(entry.runtime_data)])


class ControlData(ExtraStoredData):
    """Kept through a restart: a manual hold, which source runs since when, and the measured COP."""

    def __init__(
        self,
        hold_until: datetime | None,
        source_since: tuple[str, datetime] | None,
        cop: tuple[str, CopSpan] | None = None,
    ) -> None:
        self.hold_until = hold_until
        self.source_since = source_since
        self.cop = cop

    def as_dict(self) -> dict[str, Any]:
        return {
            "hold_until": self.hold_until.isoformat() if self.hold_until else None,
            "source": self.source_since[0] if self.source_since else None,
            "source_since": self.source_since[1].isoformat() if self.source_since else None,
            "cop": {
                "entity": self.cop[0],
                "start": self.cop[1].start.isoformat(),
                "end": self.cop[1].end.isoformat(),
                "value": self.cop[1].cop,
                "temperature": self.cop[1].temperature,
            } if self.cop else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ControlData:
        data = data or {}
        hold = dt_util.parse_datetime(data.get("hold_until") or "")
        since = dt_util.parse_datetime(data.get("source_since") or "")
        source = data.get("source")
        return cls(hold, (source, since) if source and since else None, _kept_cop(data.get("cop")))


def _kept_cop(data: dict[str, Any] | None) -> tuple[str, CopSpan] | None:
    data = data or {}
    start = dt_util.parse_datetime(data.get("start") or "")
    end = dt_util.parse_datetime(data.get("end") or "")
    cop = usable(data.get("value"))
    if not data.get("entity") or start is None or end is None or cop is None:
        return None
    return data["entity"], CopSpan(start, end, cop, data.get("temperature"))


class ControlSwitch(HeatSourceEntity, SwitchEntity, RestoreEntity):
    _attr_icon = "mdi:auto-mode"

    def __init__(self, coordinator: HeatSourceCoordinator) -> None:
        super().__init__(coordinator, "control")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.add_control_listener(self._control_changed))
        last = await self.async_get_last_state()
        extra = await self.async_get_last_extra_data()
        kept = ControlData.from_dict(extra.as_dict() if extra else None)
        await self.coordinator.async_restore(
            last is not None and last.state == "on", kept.hold_until, kept.source_since, kept.cop
        )

    @property
    def extra_restore_state_data(self) -> ControlData:
        return ControlData(self.coordinator.hold_until, self.coordinator.source_since, self.coordinator.cop_to_keep())

    @callback
    def _control_changed(self) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool:
        return self.coordinator.control_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(False)
        self.async_write_ha_state()
