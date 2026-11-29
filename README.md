# Heat Source Planner for Home Assistant

Heat with the heat pump or with the gas boiler, whichever gives the cheaper kWh of heat, now and for the rest of today and tomorrow.

- **Honest cost of heat:** heat pump = electricity price / COP (your heat pump's measured COP, or a curve against the outdoor temperature), gas boiler = gas price / efficiency. Space heating and hot water (DHW) are compared separately, because hot water lowers both the COP and the boiler's efficiency.
- **Any electricity price:** a price series (for example [OPCOM PZU](https://github.com/RaduSimonica/ha-opcom-pzu)'s *Upcoming prices*, 15-minute intervals) or two sensors with the current buy and sell price (a fixed tariff).
- **Solar surplus:** energy that would go to the grid is priced at the sell price, so the heat pump runs on the sun when that pays.
- **A plan you can chart:** one row per interval for the rest of today and tomorrow, using the hourly weather forecast, the solar forecast from the Energy dashboard and the house's usual load. It keeps minimum run times and a margin, so it does not flap.

> **Beta.** Out of the box it only advises: it recommends a source and shows a plan. It sets your heat source switch only after you turn on its *Control* switch (see [Acting](#acting)), and then also goes to gas when the grid is lost. A hot-water boost comes later (see the [roadmap](ROADMAP.md)). Please report what you find in the [issues](https://github.com/RaduSimonica/ha-thermal-arbitrage/issues) and attach the diagnostics file (*Settings → Devices & services → Heat Source Planner → three dots → Download diagnostics*).

## Known limitations

- **The COP comes from a curve you set**, outdoor temperature against COP, fitted to a measured COP if you give one. The defaults are typical for a low-temperature floor heating system. With a measured COP sensor the curve only gives the shape (how the COP changes with the temperature); learning the shape from history is on the roadmap.
- **A measured COP sensor should always have a value.** A live COP that exists only while the heat pump runs, and jumps at start and stop, is a poor input: the planner needs a COP most when the heat pump is off. A daily COP (today's heat out / electricity in) works well. Readings outside 0.5 to 15 are ignored.
- **The gas price and the efficiency must be on the same basis.** Romanian invoices bill the gross calorific value (PCS); on that basis a condensing boiler reaches about 90 to 97 % (figures above 100 % are on the net basis). Hot water at about 70 °C barely condenses, hence the separate, lower default.
- **Sun is worth the sell price, not nothing.** It counts as surplus (priced at the sell price) when it would otherwise be exported. With a battery that is decided per day: on a day the battery fills anyway, sun the heat pump uses would only have been exported later, so all of it counts, including what goes into the battery now. On a day the battery does not fill, the sun is kept for the evening, where it saves buying at the buy price, so it does not count. Only the export at the grid meter counts as surplus now, plus the battery's charging power (if you set it) on a day it fills.
- **The solar forecast can be far off** (on 29 Nov 2026 the panels made twice the forecast all day). With a *Solar power* sensor, the rest of today is scaled by how far off the forecast was in today's finished hours (0.25× to 3×, once at least 1 kWh was forecast so far), and the next hour follows the live reading. Tomorrow's forecast is used as it is.
- **Whether the battery fills is an estimate:** it follows the battery from its level now through the solar forecast and the house's usual load, discharging down to the reserve you set. The estimate does not know about the battery being charged from the grid or about other plans (such as Battery Planner's).
- **The forecast surplus is an estimate:** solar forecast minus the house's average load for that hour of the day (weekdays and weekends apart, last four weeks), with the heat pump's own use taken out (set the heat pump power sensor). The car's charging stays in, as measured.
- **Without a weather entity** the plan uses the outdoor temperature of now for every hour; without any temperature it uses the measured COP for every hour. With neither a temperature nor a measured COP the heat pump's cost is unknown: the gas costs still show, *Recommended source* lists what is `missing`, and a repair issue says what to set.
- **Grid losses and hot-water demand are events**, not in the plan.
- **A manual hold does not survive a restart.** After a restart the integration follows the plan (or the forced mode) again.

## Install

HACS → Custom repositories → add this repository as *Integration* → install → restart. Then *Settings → Devices & services → Add integration → Heat Source Planner*.

**Snapshots:** new things first appear as pre-releases (`vX.Y.Z-snapshot.N`). To try them, open the repository in HACS, menu → *Show beta versions*, then update.

## Setup

1. **Electricity prices**, one of:
   - **Price series** (dynamic tariff): a sensor with a `prices` attribute ([price series contract](https://github.com/RaduSimonica/ha-opcom-pzu/blob/main/docs/price-series.md)), such as OPCOM PZU's *Upcoming prices*.
   - **Price sensors** (fixed tariff): a sensor with the buy price and an optional one with the sell price, per kWh with VAT. No such sensors yet? Create two first: *Settings → Devices & services → Helpers → Create helper → Number*, one per price.
2. **Gas and heat pump:** gas price per kWh (a number, or a sensor such as an `input_number` you update with each invoice) and the boiler efficiency for heating and for hot water. Under *Advanced: heat pump* (collapsed, the defaults suit most users): the heat pump's efficiency (COP) at each outdoor temperature, for heating and hot water (`-10: 2.2, 0: 3.2, 10: 4.4` means 2.2 at -10 °C and so on), and about how much electricity it uses while running.
3. **Sensors**, all optional, but give at least an outdoor temperature, a weather entity or a measured COP:

| Sensor | What it is for |
|---|---|
| Heat source switch, and what its *on* means | what runs and since when; the switch the integration sets when *Control* is on |
| Grid connection, and the state that means connected | gas when the grid is lost (default connected state `grid`; `on` for a binary sensor) |
| Controller running on its own | a sensor that is on while the heating controller runs by itself (e.g. after losing contact with Home Assistant, until it hands control back); meanwhile the integration leaves the switch alone |
| Outdoor temperature, weather entity | the COP from the curve; the hourly forecast for the coming hours |
| Measured COP, space heating and hot water | sets the COP now and scales the curve to it |
| Grid power | the surplus now (negative = export, or tick *flip*) |
| Solar power | what the panels make now: corrects today's solar forecast |
| Heat pump power | so its own power is not counted against it |
| House power | learned for the surplus forecast (needs long-term statistics) |
| Battery state of charge, capacity and reserve | whether the battery fills today (and tomorrow) anyway |
| Battery power (positive = charging) | charging counts as surplus now on a day the battery fills |

Everything can be changed later under *Configure*, which also has **Behaviour**: minimum run times (30 min heat pump, 15 min gas), the margin (switch only when the other source is cheaper by at least 10 % **and** 0.02 per kWh of heat), how long to wait after a manual change (2 h), and the grid-loss failover: gas after 5 min without the grid, back to the plan after 30 min of stable grid, and whether a lost grid beats a manual change and a forced heat pump (on).

## How it decides

For each interval the cost of a kWh of heat is worked out for both sources. The electricity price for the heat pump is the **sell** price for the part of its power the surplus covers, and the **buy** price for the rest.

- **Now** uses what is happening now: the measured COP (or the curve at the live outdoor temperature) and the export at the grid meter (with the heat pump's own power added back, so it is not counted against itself), plus the battery's charging on a day it fills anyway.
- **The future** uses the forecasts: the curve at the hourly temperature (scaled to the measured COP) and the solar forecast minus the house's usual load.
- The plan starts from the source that runs now (from the switch) and keeps it until the other is cheaper by the margin and the current one has run its minimum time.

The plan is redone every 15 minutes and whenever the prices, the gas price or the switch change.

## Acting

The integration sets the heat source switch only while **`switch.heat_source_planner_control`** is on. It is off after installing; its state and the mode survive restarts.

- It sets only the heat source switch, never the heat demand.
- **`select.heat_source_planner_mode`**: `auto` follows the plan's choice for now (which keeps the minimum run times and the margin, so it does not flap); `heat_pump` or `gas_boiler` force that source.
- **A manual change wins.** When you, or anything else, flip the heat source switch while *Control* is on, the integration leaves it alone for 2 hours (*Behaviour*), then follows the plan again. Choosing a mode ends the wait early. Its own changes are told apart from yours.
- **The controller wins when it runs on its own.** While the *Controller running on its own* sensor is on (for example while the controller hands control back after losing contact with Home Assistant), the switch is left alone. While contact is lost the switch is unavailable anyway: the state is `no_switch`.
- **No data, no change.** Without a recommendation (no price, no COP) it does nothing.
- **Grid lost → gas.** With a *Grid connection* sensor set: when the grid has been gone for 5 minutes it switches to gas, whatever the plan or the battery level. Short drops do not count. Gas stays until the grid has been back for 30 minutes without a drop; then the plan decides, so the heat pump returns only if it is the cheaper source. By default this also beats a manual change and the mode *Heat pump* (*Behaviour*, so the heat pump does not empty the battery); the controller running on its own still wins. An unavailable grid sensor is not taken for a lost grid.
- **`sensor.heat_source_planner_control_state`** says what it does: `off`, `following_plan`, `forced`, `manual_hold` (with `hold_until`), `failover`, `grid_lost` (with `grid_lost_since`, `grid_back_since`), `no_data`, `no_switch`; with `last_action` and when. The diagnostics file has the last 20 actions.

## Entities

| Entity | What it shows |
|---|---|
| `sensor.heat_source_planner_recommended_source` | `heat_pump` or `gas_boiler`, with `reason` (`cheaper`, `solar_surplus`, `margin`, `min_run_time`, `no_data`), what runs now and since when, which is cheaper for hot water, and `missing` (`electricity_price`, `cop`) when there is no recommendation |
| `sensor.heat_source_planner_cheaper_by`, `..._dhw_cheaper_by` | how much cheaper the cheaper source is now, in % of the dearer one (100 % = free), with attribute `source`: *gas 31 % cheaper*, or on sun that would be wasted *heat pump 100 % cheaper* |
| `binary_sensor.heat_source_planner_heat_pump_preferred` | on when the heat pump is recommended |
| `sensor.heat_source_planner_heat_pump_heat_cost`, `..._gas_boiler_heat_cost` | cost of a kWh of heat now, space heating |
| `sensor.heat_source_planner_heat_pump_dhw_cost`, `..._gas_boiler_dhw_cost` | the same for hot water |
| `sensor.heat_source_planner_electricity_price` | the electricity price used now (sell and buy mixed by the surplus) |
| `sensor.heat_source_planner_cop_heating`, `..._cop_dhw` | COP now |
| `sensor.heat_source_planner_break_even_cop`, `..._break_even_price` | the COP, or the electricity price, at which both sources cost the same |
| `sensor.heat_source_planner_surplus` | kW that would go to the grid now with the heat pump off |
| `sensor.heat_source_planner_next_change` | when the plan expects the other source, with which and why |
| `sensor.heat_source_planner_plan` | number of planned switches; attribute `plan` with the rows below |

Each plan row:

```yaml
- start: "2026-11-28T14:00:00+02:00"
  end: "2026-11-28T14:15:00+02:00"
  source: heat_pump
  reason: solar_surplus
  buy: 1.3138
  sell: 0.9
  electricity: 0.9          # price used for the heat pump
  outdoor_temp: 4.5
  cop: 3.74
  cop_dhw: 2.86
  heat_pump_cost: 0.2406    # per kWh of heat
  gas_boiler_cost: 0.3337
  heat_pump_dhw_cost: 0.3147
  gas_boiler_dhw_cost: 0.3729
  dhw_cheaper: heat_pump
  cheaper: heat_pump        # space heating
  cheaper_by: 27.9          # % of the dearer source
  dhw_cheaper_by: 15.6
  surplus_kw: 2.1
```

## Tile

A tile that reads *Gas boiler · 31 %*:

```yaml
type: tile
entity: sensor.heat_source_planner_cheaper_by
name: Cheaper to run
state_content: [source, state]
```

## Chart

[`examples/dashboards/heat-plan.yaml`](examples/dashboards/heat-plan.yaml) is an [apexcharts-card](https://github.com/RomRider/apexcharts-card) with both costs, the chosen source as bars, the expected surplus and how much cheaper the heat pump is (below zero: gas).
