"""Constants for the Heat Source Planner integration."""

DOMAIN = "heat_source_planner"
NAME = "Heat Source Planner"

HEAT_PUMP = "heat_pump"
GAS_BOILER = "gas_boiler"
SOURCES = (HEAT_PUMP, GAS_BOILER)

# Electricity prices (entry data): a sensor that follows the price series contract, or two
# sensors with the current buy and sell price (a fixed tariff, for example).
CONF_PRICE_SOURCE = "price_source"
SOURCE_SERIES = "series"
SOURCE_SENSORS = "sensors"
CONF_PRICE_ENTITY = "price_entity"
CONF_BUY_ENTITY = "buy_price_entity"
CONF_SELL_ENTITY = "sell_price_entity"
PRICE_KEYS = (CONF_PRICE_SOURCE, CONF_PRICE_ENTITY, CONF_BUY_ENTITY, CONF_SELL_ENTITY)

# Gas and the two machines (options)
CONF_GAS_PRICE = "gas_price"  # per kWh on the invoice basis (PCS), VAT included
CONF_GAS_PRICE_ENTITY = "gas_price_entity"  # optional, replaces the number
CONF_EFFICIENCY_HEATING = "boiler_efficiency_heating_pct"
CONF_EFFICIENCY_DHW = "boiler_efficiency_dhw_pct"
CONF_COP_HEATING = "cop_curve_heating"  # "outdoor °C: COP" pairs
CONF_COP_DHW = "cop_curve_dhw"
CONF_HEAT_PUMP_KW = "heat_pump_power_kw"  # typical electrical power while running

# Sensors (options, all optional)
CONF_SWITCH = "heat_source_switch"
CONF_SWITCH_ON = "switch_on_means"  # which source the switch's "on" selects
CONF_OUTDOOR_ENTITY = "outdoor_temperature_entity"
CONF_WEATHER_ENTITY = "weather_entity"
CONF_GRID_ENTITY = "grid_power_entity"  # positive = import, negative = export
CONF_GRID_FLIP = "grid_power_flip"  # the sensor reports export as positive
CONF_HEAT_PUMP_POWER_ENTITY = "heat_pump_power_entity"
CONF_HOUSE_ENTITY = "house_power_entity"  # learned for the surplus forecast
CONF_BATTERY_SOC_ENTITY = "battery_soc_entity"
CONF_BATTERY_CAPACITY = "battery_capacity_kwh"
CONF_BATTERY_RESERVE = "battery_reserve_pct"  # the battery does not discharge below this
CONF_BATTERY_POWER_ENTITY = "battery_power_entity"  # positive = charging
CONF_SOLAR_POWER_ENTITY = "solar_power_entity"  # what the panels make now: corrects today's forecast
CONF_GRID_STATE_ENTITY = "grid_state_entity"  # whether the grid is there
CONF_GRID_CONNECTED_STATE = "grid_connected_state"  # the state that means "connected"
CONF_FAILOVER_ENTITY = "failover_entity"  # the controller's failover is active: hands off
CONF_COP_HEATING_ENTITY = "cop_heating_entity"  # a measured COP, fits the curve to the heat pump
CONF_COP_DHW_ENTITY = "cop_dhw_entity"
SENSOR_KEYS = (
    CONF_SWITCH,
    CONF_OUTDOOR_ENTITY,
    CONF_WEATHER_ENTITY,
    CONF_GRID_ENTITY,
    CONF_HEAT_PUMP_POWER_ENTITY,
    CONF_HOUSE_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_RESERVE,
    CONF_BATTERY_POWER_ENTITY,
    CONF_COP_HEATING_ENTITY,
    CONF_COP_DHW_ENTITY,
    CONF_FAILOVER_ENTITY,
    CONF_GRID_STATE_ENTITY,
    CONF_SOLAR_POWER_ENTITY,
)

# What a recommendation can be missing (attribute "missing" and the repair issue)
MISSING_PRICE = "electricity_price"
MISSING_COP = "cop"
ISSUE_NO_COP_INPUT = "no_cop_input"

# Behaviour (options)
CONF_MIN_RUN_HEAT_PUMP = "min_run_heat_pump_min"
CONF_MIN_RUN_GAS = "min_run_gas_boiler_min"
CONF_MARGIN_PCT = "margin_pct"
CONF_MARGIN_ABS = "margin_abs"
CONF_HOLD_HOURS = "manual_hold_hours"  # after a manual flip, leave the switch alone this long
CONF_GRID_LOST_MIN = "grid_lost_minutes"  # grid gone this long -> gas
CONF_GRID_BACK_MIN = "grid_back_minutes"  # grid stable this long -> the plan decides again
CONF_GRID_OVERRIDES = "grid_overrides"  # a lost grid beats a manual hold and a forced heat pump

DEFAULT_COP_HEATING = "-15: 1.9, -10: 2.2, -5: 2.7, 0: 3.2, 5: 3.8, 10: 4.4, 15: 5.0"
DEFAULT_COP_DHW = "-15: 1.6, -10: 1.8, -5: 2.1, 0: 2.5, 5: 2.9, 10: 3.3, 15: 3.6"

DEFAULTS = {
    CONF_GAS_PRICE: 0.317,
    CONF_EFFICIENCY_HEATING: 95.0,
    CONF_EFFICIENCY_DHW: 85.0,
    CONF_COP_HEATING: DEFAULT_COP_HEATING,
    CONF_COP_DHW: DEFAULT_COP_DHW,
    CONF_HEAT_PUMP_KW: 1.5,
    CONF_SWITCH_ON: HEAT_PUMP,
    CONF_GRID_FLIP: False,
    CONF_MIN_RUN_HEAT_PUMP: 30,
    CONF_MIN_RUN_GAS: 15,
    CONF_MARGIN_PCT: 10.0,
    CONF_MARGIN_ABS: 0.02,
    CONF_HOLD_HOURS: 2.0,
    CONF_GRID_CONNECTED_STATE: "grid",
    CONF_GRID_LOST_MIN: 5,
    CONF_GRID_BACK_MIN: 30,
    CONF_GRID_OVERRIDES: True,
}
