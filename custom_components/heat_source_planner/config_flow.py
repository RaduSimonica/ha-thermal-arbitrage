"""Config and options flow."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)

from .const import (
    CONF_BACKUP_HEATER_ENTITIES,
    CONF_BACKUP_HEATER_GAS_MIN,
    CONF_BACKUP_HEATER_MIN,
    CONF_BATTERY_ENTITY,
    CONF_BUY_ENTITY,
    CONF_COP_HEATING,
    CONF_COP_HEATING_ENTITY,
    CONF_DEFROST_ENTITY,
    CONF_EFFICIENCY_HEATING,
    CONF_FAILOVER_ENTITY,
    CONF_GAS_PRICE,
    CONF_GAS_PRICE_ENTITY,
    CONF_GRID_BACK_MIN,
    CONF_GRID_CONNECTED_STATE,
    CONF_GRID_LOST_MIN,
    CONF_GRID_OVERRIDES,
    CONF_GRID_STATE_ENTITY,
    CONF_HOLD_HOURS,
    CONF_HP_ERROR_ENTITIES,
    CONF_HP_ERROR_MIN,
    CONF_HP_OK_MIN,
    CONF_MARGIN_ABS,
    CONF_MARGIN_PCT,
    CONF_MIN_RUN_GAS,
    CONF_MIN_RUN_HEAT_PUMP,
    CONF_OUTDOOR_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_PRICE_SOURCE,
    CONF_SELL_ENTITY,
    CONF_SOLAR_POWER_ENTITY,
    CONF_SWITCH,
    CONF_SWITCH_ON,
    CONF_WEATHER_ENTITY,
    DEFAULTS,
    DOMAIN,
    NAME,
    OBSOLETE_KEYS,
    SENSOR_KEYS,
    SOURCE_SENSORS,
    SOURCE_SERIES,
    SOURCES,
)
from .cop import CurveError, parse_curve
from .prices import parse_prices

_NUMERIC = EntitySelector(EntitySelectorConfig(domain=["sensor", "number", "input_number"]))
_SERIES = EntitySelector(EntitySelectorConfig(domain="sensor"))


def _num(minimum: float, maximum: float, step: float | str, unit: str | None = None) -> NumberSelector:
    config = NumberSelectorConfig(min=minimum, max=maximum, step=step, mode=NumberSelectorMode.BOX)
    if unit:
        config["unit_of_measurement"] = unit
    return NumberSelector(config)


HEAT_PUMP_SECTION = "heat_pump"  # collapsed: the defaults suit most users


def heat_pump_schema() -> dict:
    return {
        vol.Required(CONF_COP_HEATING): TextSelector(),
    }


def heat_schema() -> dict:
    return {
        vol.Required(CONF_GAS_PRICE): _num(0, 100, "any"),
        vol.Optional(CONF_GAS_PRICE_ENTITY): _NUMERIC,
        vol.Required(CONF_EFFICIENCY_HEATING): _num(50, 120, 0.5, "%"),
        vol.Required(HEAT_PUMP_SECTION): section(vol.Schema(heat_pump_schema()), {"collapsed": True}),
    }


def heat_suggested(values: dict[str, Any]) -> dict[str, Any]:
    """Suggested values for the heat page, with the heat pump fields inside their section."""
    flat = {k: v for k, v in heat_schema().items() if k.schema != HEAT_PUMP_SECTION}
    return _suggested(flat, values) | {HEAT_PUMP_SECTION: _suggested(heat_pump_schema(), values)}


def flatten_heat(values: dict[str, Any]) -> dict[str, Any]:
    """The submitted page, with the section's fields brought up to the top level."""
    out = {k: v for k, v in values.items() if k != HEAT_PUMP_SECTION}
    return out | dict(values.get(HEAT_PUMP_SECTION) or {})


def sensors_schema() -> dict:
    return {
        vol.Optional(CONF_SWITCH): EntitySelector(EntitySelectorConfig(domain=["switch", "input_boolean"])),
        vol.Required(CONF_SWITCH_ON): SelectSelector(
            SelectSelectorConfig(options=list(SOURCES), translation_key="source")
        ),
        vol.Optional(CONF_FAILOVER_ENTITY): EntitySelector(
            EntitySelectorConfig(domain=["binary_sensor", "input_boolean"])
        ),
        vol.Optional(CONF_GRID_STATE_ENTITY): EntitySelector(
            EntitySelectorConfig(domain=["sensor", "binary_sensor", "input_boolean", "input_select"])
        ),
        vol.Optional(CONF_GRID_CONNECTED_STATE): TextSelector(),
        vol.Optional(CONF_OUTDOOR_ENTITY): _NUMERIC,
        vol.Optional(CONF_WEATHER_ENTITY): EntitySelector(EntitySelectorConfig(domain="weather")),
        vol.Optional(CONF_COP_HEATING_ENTITY): _NUMERIC,
        vol.Optional(CONF_SOLAR_POWER_ENTITY): _NUMERIC,
        vol.Optional(CONF_BATTERY_ENTITY): _NUMERIC,
        vol.Optional(CONF_HP_ERROR_ENTITIES): EntitySelector(
            EntitySelectorConfig(domain=["sensor", "binary_sensor"], multiple=True)
        ),
        vol.Optional(CONF_BACKUP_HEATER_ENTITIES): EntitySelector(
            EntitySelectorConfig(domain=["binary_sensor", "input_boolean"], multiple=True)
        ),
        vol.Optional(CONF_DEFROST_ENTITY): EntitySelector(EntitySelectorConfig(domain=["binary_sensor", "input_boolean"])),
    }


def behaviour_schema() -> dict:
    return {
        vol.Required(CONF_MIN_RUN_HEAT_PUMP): _num(0, 720, 1, "min"),
        vol.Required(CONF_MIN_RUN_GAS): _num(0, 720, 1, "min"),
        vol.Required(CONF_MARGIN_PCT): _num(0, 100, 0.5, "%"),
        vol.Required(CONF_MARGIN_ABS): _num(0, 10, "any"),
        vol.Required(CONF_HOLD_HOURS): _num(0, 48, 0.25, "h"),
        vol.Required(CONF_GRID_LOST_MIN): _num(0, 240, 1, "min"),
        vol.Required(CONF_GRID_BACK_MIN): _num(0, 720, 1, "min"),
        vol.Optional(CONF_GRID_OVERRIDES): BooleanSelector(),
        vol.Required(CONF_HP_ERROR_MIN): _num(0, 240, 1, "min"),
        vol.Required(CONF_HP_OK_MIN): _num(0, 720, 1, "min"),
        vol.Required(CONF_BACKUP_HEATER_MIN): _num(0, 240, 1, "min"),
        vol.Required(CONF_BACKUP_HEATER_GAS_MIN): _num(0, 1440, 1, "min"),
    }


def _suggested(schema: dict, values: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for key in schema:
        name = key.schema
        value = values.get(name, DEFAULTS.get(name))
        if value is not None:
            out[name] = value
    return out


def heat_errors(values: dict[str, Any]) -> dict[str, str]:
    for key in (CONF_COP_HEATING,):
        try:
            parse_curve(values.get(key, ""))
        except CurveError:
            return {"base": f"bad_{key}"}  # shown above the form, the field sits in a collapsed section
    return {}


def heat_values(values: dict[str, Any]) -> dict[str, Any]:
    """Store the curves in a tidy form."""
    out = dict(values)
    for key in (CONF_COP_HEATING,):
        out[key] = parse_curve(out[key]).text()
    return out


def _clear_emptied(values: dict[str, Any], submitted: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    """The frontend leaves an emptied optional field out: that means 'cleared'."""
    values = values | submitted
    for key in keys:
        if key not in submitted:
            values.pop(key, None)
    return values


def _series_errors(hass, values: dict[str, Any]) -> dict[str, str]:
    state = hass.states.get(values.get(CONF_PRICE_ENTITY, ""))
    if state is not None and parse_prices(state.attributes.get("prices")):
        return {}
    try:
        float(state.state) if state else float("x")
    except ValueError:
        return {"base": "no_prices"}
    return {"base": "not_a_series"}  # one price, not a series: the other menu option fits


def _sensor_errors(hass, values: dict[str, Any]) -> dict[str, str]:
    state = hass.states.get(values.get(CONF_BUY_ENTITY, ""))
    try:
        float(state.state) if state else float("x")
    except ValueError:
        return {"base": "no_price"}
    return {}


SERIES_SCHEMA = vol.Schema({vol.Required(CONF_PRICE_ENTITY): _SERIES})
SENSORS_SCHEMA = vol.Schema({vol.Required(CONF_BUY_ENTITY): _NUMERIC, vol.Optional(CONF_SELL_ENTITY): _NUMERIC})


class HeatSourceConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._options: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["source_series", "source_sensors"])

    async def async_step_source_series(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _series_errors(self.hass, user_input)
            if not errors:
                self._data = {CONF_PRICE_SOURCE: SOURCE_SERIES} | user_input
                return await self.async_step_heat()
        return self.async_show_form(
            step_id="source_series",
            data_schema=self.add_suggested_values_to_schema(SERIES_SCHEMA, user_input or {}),
            errors=errors,
        )

    async def async_step_source_sensors(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _sensor_errors(self.hass, user_input)
            if not errors:
                self._data = {CONF_PRICE_SOURCE: SOURCE_SENSORS} | user_input
                return await self.async_step_heat()
        return self.async_show_form(
            step_id="source_sensors",
            data_schema=self.add_suggested_values_to_schema(SENSORS_SCHEMA, user_input or {}),
            errors=errors,
        )

    async def async_step_heat(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            values = flatten_heat(user_input)
            errors = heat_errors(values)
            if not errors:
                self._options = heat_values(values)
                return await self.async_step_sensors()
        return self.async_show_form(
            step_id="heat",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(heat_schema()), user_input or heat_suggested({})
            ),
            errors=errors,
        )

    async def async_step_sensors(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The sensors, all optional, so the first setup gives a working plan."""
        schema = sensors_schema()
        if user_input is not None:
            return self.async_create_entry(title=NAME, data=self._data, options=self._options | user_input)
        return self.async_show_form(
            step_id="sensors",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), _suggested(schema, {})),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return HeatSourceOptionsFlow()


class HeatSourceOptionsFlow(OptionsFlow):
    """Menu of settings pages. Nothing is saved until 'Save and close'."""

    def __init__(self) -> None:
        self._options: dict[str, Any] = {}
        self._data: dict[str, Any] = {}
        self._loaded = False

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if not self._loaded:
            self._options = dict(self.config_entry.options)
            self._data = dict(self.config_entry.data)
            self._loaded = True
        return self.async_show_menu(step_id="init", menu_options=["source", "heat", "sensors", "behaviour", "finish"])

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._data != dict(self.config_entry.data):
            self.hass.config_entries.async_update_entry(self.config_entry, data=self._data)
        options = {k: v for k, v in self._options.items() if k not in OBSOLETE_KEYS}
        return self.async_create_entry(data=options)

    async def async_step_source(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="source", menu_options=["source_series", "source_sensors"])

    async def async_step_source_series(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _series_errors(self.hass, user_input)
            if not errors:
                self._data = {CONF_PRICE_SOURCE: SOURCE_SERIES} | user_input
                return await self.async_step_init()
        return self.async_show_form(
            step_id="source_series",
            data_schema=self.add_suggested_values_to_schema(SERIES_SCHEMA, user_input or self._data),
            errors=errors,
        )

    async def async_step_source_sensors(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _sensor_errors(self.hass, user_input)
            if not errors:
                self._data = {CONF_PRICE_SOURCE: SOURCE_SENSORS} | user_input
                return await self.async_step_init()
        return self.async_show_form(
            step_id="source_sensors",
            data_schema=self.add_suggested_values_to_schema(SENSORS_SCHEMA, user_input or self._data),
            errors=errors,
        )

    async def async_step_heat(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            values = flatten_heat(user_input)
            errors = heat_errors(values)
            if not errors:
                self._options = _clear_emptied(self._options, heat_values(values), (CONF_GAS_PRICE_ENTITY,))
                return await self.async_step_init()
        return self.async_show_form(
            step_id="heat",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(heat_schema()), user_input or heat_suggested(self._options)
            ),
            errors=errors,
        )

    async def async_step_sensors(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        schema = sensors_schema()
        if user_input is not None:
            self._options = _clear_emptied(self._options, user_input, SENSOR_KEYS + (CONF_GRID_CONNECTED_STATE,))
            return await self.async_step_init()
        return self.async_show_form(
            step_id="sensors",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), _suggested(schema, self._options)),
        )

    async def async_step_behaviour(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        schema = behaviour_schema()
        if user_input is not None:
            self._options |= user_input
            return await self.async_step_init()
        return self.async_show_form(
            step_id="behaviour",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), _suggested(schema, self._options)),
        )
