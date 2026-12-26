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
CONF_COP_HEATING = "cop_curve_heating"  # "outdoor °C: COP" pairs

# Sensors (options, all optional)
CONF_SWITCH = "heat_source_switch"
CONF_SWITCH_ON = "switch_on_means"  # which source the switch's "on" selects
CONF_OUTDOOR_ENTITY = "outdoor_temperature_entity"
CONF_WEATHER_ENTITY = "weather_entity"
CONF_SOLAR_POWER_ENTITY = "solar_power_entity"  # what the panels make now: is there sun?
CONF_BATTERY_ENTITY = "battery_soc_entity"  # the house battery's charge (%): too low -> no run on the sun
CONF_GRID_STATE_ENTITY = "grid_state_entity"  # whether the grid is there
CONF_GRID_CONNECTED_STATE = "grid_connected_state"  # the state that means "connected"
CONF_FAILOVER_ENTITY = "failover_entity"  # the controller's failover is active: hands off
CONF_HP_ERROR_ENTITIES = "heat_pump_error_entities"  # error codes/types: any problem for a while -> gas
CONF_BACKUP_HEATER_ENTITIES = "backup_heater_entities"  # the backup heater runs (COP 1) -> gas for a while
CONF_DEFROST_ENTITY = "defrost_entity"  # the heat pump defrosts: no switching for the plan meanwhile
CONF_COP_HEATING_ENTITY = "cop_heating_entity"  # a measured COP (its median while running), fits the curve
SENSOR_KEYS = (
    CONF_SWITCH,
    CONF_OUTDOOR_ENTITY,
    CONF_WEATHER_ENTITY,
    CONF_SOLAR_POWER_ENTITY,
    CONF_BATTERY_ENTITY,
    CONF_COP_HEATING_ENTITY,
    CONF_FAILOVER_ENTITY,
    CONF_GRID_STATE_ENTITY,
    CONF_HP_ERROR_ENTITIES,
    CONF_BACKUP_HEATER_ENTITIES,
    CONF_DEFROST_ENTITY,
)

# Settings of earlier versions (surplus, solar forecast, battery model, hot water, the sun threshold that is
# now a number entity): dropped when the options are saved
LEGACY_SUN_KW = "sun_min_kw"  # read once as the first value of the Solar start number
OBSOLETE_KEYS = (
    "grid_power_entity", "grid_power_flip", "heat_pump_power_entity", "heat_pump_power_kw", "house_power_entity",
    "battery_power_entity", "battery_capacity_kwh", "battery_reserve_pct",
    "boiler_efficiency_dhw_pct", "cop_curve_dhw", "cop_dhw_entity", LEGACY_SUN_KW,
)

# Entities of earlier versions: removed from the entity registry at start-up
RETIRED_SENSORS = ("surplus", "heat_pump_dhw_cost", "gas_boiler_dhw_cost", "dhw_cheaper_by", "cop_dhw")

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
CONF_HP_ERROR_MIN = "heat_pump_error_minutes"  # an error this long -> gas
CONF_HP_OK_MIN = "heat_pump_ok_minutes"  # no error this long -> the plan decides again
CONF_BACKUP_HEATER_MIN = "backup_heater_minutes"  # the backup heater this long -> gas
CONF_BACKUP_HEATER_GAS_MIN = "backup_heater_gas_minutes"  # then gas this long before the heat pump may try again

# Number entities (changed on the fly, restored after a restart): their keys and first values
NUM_PREFER = "prefer_heat_pump"  # the heat pump counts as cheaper up to this % dearer than gas
NUM_SUN_START = "sun_start"  # kW of solar from which the heat pump runs on sun
NUM_SUN_STOP = "sun_stop"  # kW of solar below which a run on sun ends
NUM_BATTERY_START = "battery_start"  # % of battery below which the heat pump does not start on sun
NUM_BATTERY_STOP = "battery_stop"  # % of battery below which a run on sun ends
NUMBER_DEFAULTS = {NUM_PREFER: 0.0, NUM_SUN_START: 2.0, NUM_SUN_STOP: 1.5, NUM_BATTERY_START: 50.0, NUM_BATTERY_STOP: 30.0}

DEFAULT_COP_HEATING = "-15: 1.9, -10: 2.2, -5: 2.7, 0: 3.2, 5: 3.8, 10: 4.4, 15: 5.0"

DEFAULTS = {
    CONF_GAS_PRICE: 0.317,
    CONF_EFFICIENCY_HEATING: 95.0,
    CONF_COP_HEATING: DEFAULT_COP_HEATING,
    CONF_SWITCH_ON: HEAT_PUMP,
    CONF_MIN_RUN_HEAT_PUMP: 120,
    CONF_MIN_RUN_GAS: 60,
    CONF_MARGIN_PCT: 10.0,
    CONF_MARGIN_ABS: 0.02,
    CONF_HOLD_HOURS: 2.0,
    CONF_GRID_CONNECTED_STATE: "grid",
    CONF_GRID_LOST_MIN: 5,
    CONF_GRID_BACK_MIN: 30,
    CONF_GRID_OVERRIDES: True,
    CONF_HP_ERROR_MIN: 5,
    CONF_HP_OK_MIN: 30,
    CONF_BACKUP_HEATER_MIN: 10,
    CONF_BACKUP_HEATER_GAS_MIN: 120,
}
