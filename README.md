# Heat Source Planner for Home Assistant

Heat with the heat pump or with the gas boiler: the heat pump while the sun shines, and otherwise whichever gives the cheaper kWh of heat. Built to burn as little gas as possible without paying much for it.

- **Honest cost of heat:** heat pump = electricity price / COP (your heat pump's measured COP, or a curve against the outdoor temperature), gas boiler = gas price / efficiency. For space heating; hot water is not compared.
- **Any electricity price:** a price series (for example [OPCOM PZU](https://github.com/RaduSimonica/ha-opcom-pzu)'s *Upcoming prices*, 15-minute intervals) or two sensors with the current buy and sell price (a fixed tariff).
- **A greedy sun rule:** from 2 kW of solar until it falls below 1.5 kW (*Solar start* and *Solar stop*, sliders you change on the fly; the gap keeps a cloud from flipping it), the heat pump runs, even if gas is cheaper. Measured now, no solar forecast.
- **The sun charges the battery first:** with a battery sensor set, the heat pump does not start on the sun below *Battery start* (50 %), and a run on the sun ends below *Battery stop* (30 %). When the heat pump is the cheaper source at the buy price, it runs whatever the battery.
- **Burn less gas for a little money:** `number.heat_source_planner_prefer_heat_pump_up_to` (0 % by default) lets the heat pump run while it costs at most that much more than gas. Change it on the fly from a dashboard.
- **A plan you can chart:** one row per interval for the rest of today and tomorrow, from the prices and the hourly weather forecast. It keeps minimum run times and a margin, so it does not flap.

> **Beta.** Out of the box it only advises: it recommends a source and shows a plan. It sets your heat source switch only after you turn on its *Control* switch (see [Acting](#acting)), and then also goes to gas when the grid is lost. A hot-water boost comes later (see the [roadmap](ROADMAP.md)). Please report what you find in the [issues](https://github.com/RaduSimonica/ha-thermal-arbitrage/issues) and attach the diagnostics file (*Settings → Devices & services → Heat Source Planner → three dots → Download diagnostics*).

## Known limitations

- **The COP comes from a curve you set**, outdoor temperature against COP, fitted to a measured COP if you give one. The defaults are typical for a low-temperature floor heating system. With a measured COP sensor the curve only gives the shape (how the COP changes with the temperature); learning the shape from history is on the roadmap.
- **A measured COP is smoothed.** A live COP falls to 1 or 2 whenever the heat pump starts, stops or slows down, so the planner uses the median over the last 3 hours of running (at most a day old), without the first 15 minutes after each start. It follows a real change after about an hour and a half of running. Until there are 30 minutes of readings the curve is used. The sensor should cover space heating only and read 0 or be unavailable otherwise (hot water, defrost, off). Readings outside 0.5 to 15 are ignored.
- **The battery level does not say where its energy came from.** It may have been charged from the grid, so a full battery never makes the heat pump look cheaper: the buy price counts. A heat pump that runs on price may also use the battery down to its own reserve.
- **The gas price and the efficiency must be on the same basis.** Romanian invoices bill the gross calorific value (PCS); on that basis a condensing boiler reaches about 90 to 97 % (figures above 100 % are on the net basis).
- **The sun rule is greedy on purpose: it trades a little money for less gas.** It does not know where the sun would otherwise go. If it would be exported (sell 0.8, COP 3), the heat pump is about 20 % cheaper than gas; if it would charge the battery for the evening (buy 1.31), it costs about 30 % more for those hours; in the cold (COP 2.2) more. Raise *Solar start* to run on the sun less often.
- **The sun is measured now, never forecast.** The plan for the coming hours assumes no sun: it shows what happens on grid power, and the sun switches to the heat pump when it is really there. (Solar forecasts were too far off: on 29 Nov 2026 the panels made twice the forecast, and the next day's forecast changed by a third within hours.)
- **The costs and *Cheaper by* are at the buy price.** While the heat pump runs on the sun they can still say gas is cheaper; the *reason* `sun` says why it runs.
- **Without a weather entity** the plan uses the outdoor temperature of now for every hour; without any temperature it uses the measured COP for every hour. With neither a temperature nor a measured COP the heat pump's cost is unknown: the gas costs still show, *Recommended source* lists what is `missing`, and a repair issue says what to set.
- **A heat pump error is seen only through the sensors you give** (e.g. ESPAltherma's error codes). The heating controller does not fall back to gas by itself: its failover covers losing Home Assistant, not a failed heat pump. An error sensor that is unavailable (ESPAltherma offline) does not count as an error.
- **The backup heater can also run for hot water** (the heat pump heats the tank on its own). A long backup heater run for hot water then sends space heating to gas for a while too.
- **Grid losses are events**, not in the plan.

## Install

HACS → Custom repositories → add this repository as *Integration* → install → restart. Then *Settings → Devices & services → Add integration → Heat Source Planner*.

**Snapshots:** new things first appear as pre-releases (`vX.Y.Z-snapshot.N`). To try them, open the repository in HACS, menu → *Show beta versions*, then update.

## Setup

1. **Electricity prices**, one of:
   - **Price series** (dynamic tariff): a sensor with a `prices` attribute ([price series contract](https://github.com/RaduSimonica/ha-opcom-pzu/blob/main/docs/price-series.md)), such as OPCOM PZU's *Upcoming prices*.
   - **Price sensors** (fixed tariff): a sensor with the buy price and an optional one with the sell price, per kWh with VAT. No such sensors yet? Create two first: *Settings → Devices & services → Helpers → Create helper → Number*, one per price.
2. **Gas and heat pump:** gas price per kWh (a number, or a sensor such as an `input_number` you update with each invoice) and the boiler efficiency. Under *Advanced: heat pump* (collapsed, the defaults suit most users): the heat pump's efficiency (COP) at each outdoor temperature (`-10: 2.2, 0: 3.2, 10: 4.4` means 2.2 at -10 °C and so on).
3. **Sensors**, all optional, but give at least an outdoor temperature, a weather entity or a measured COP:

| Sensor | What it is for |
|---|---|
| Heat source switch, and what its *on* means | what runs and since when; the switch the integration sets when *Control* is on |
| Grid connection, and the state that means connected | gas when the grid is lost (default connected state `grid`; `on` for a binary sensor) |
| Controller running on its own | a sensor that is on while the heating controller runs by itself (e.g. after losing contact with Home Assistant, until it hands control back); meanwhile the integration leaves the switch alone |
| Outdoor temperature, weather entity | the COP from the curve; the hourly forecast for the coming hours |
| Measured COP (space heating; live or daily) | its median while running sets the COP and scales the curve |
| Solar power | what the panels make now (all of them): is there sun? |
| Battery charge | the house battery in %: too low means no run on the sun |
| Heat pump error sensors (one or more) | e.g. ESPAltherma's indoor and outdoor error codes: a problem (on, a number other than 0, a text other than *Normal*/*OK*/*Online*) that lasts means gas |
| Backup heater sensors (one or more) | e.g. ESPAltherma's backup heater steps: a backup heater that keeps running means gas for a while |
| Defrost sensor | no switching for the plan while the heat pump defrosts |

Everything can be changed later under *Configure*, which also has **Behaviour**: minimum run times (120 min heat pump, 60 min gas), the margin (leave gas for the heat pump by price only when it is cheaper by at least 10 % **and** 0.02 per kWh of heat), how long to wait after a manual change (2 h), and the grid-loss failover: gas after 5 min without the grid, back to the plan after 30 min of stable grid, whether a lost grid beats a manual change and a forced heat pump (on), and the heat pump's health: gas after 5 min of an error, back after 30 min without one; gas after 10 min of backup heater, for at least 120 min.

## How it decides

For each interval the cost of a kWh of heat is worked out for both sources at the **buy** price. Then, the first that applies:

1. **Sun:** from *Solar start* (2 kW) until the solar power falls below *Solar stop* (1.5 kW), the heat pump. Not when the battery is low: below *Battery start* (50 %) such a run does not start, and below *Battery stop* (30 %) it ends (reason `battery_low`), after the minimum run time.
2. **Otherwise the cheaper source:** gas, or the heat pump in cheap hours on a dynamic tariff. With *Prefer heat pump up to* at, say, 15 %, the heat pump counts as cheaper while it costs at most 15 % more than gas (reason `preferred`): at a buy price of 1.31 that is a COP of about 3.4 or better.

- **Now** uses what is happening now: the measured COP (its median while running, or the curve at the live outdoor temperature), the solar power and the battery.
- **The future** uses the prices and the curve at the hourly temperature (scaled to the measured COP), with no sun and no battery limit.
- The plan starts from the source that runs now (from the switch) and keeps it until the other wins and the current one has run its minimum time. Going to the heat pump by price also needs it to be cheaper by the margin; gas comes back as soon as it is cheaper. The band between keeps it from flapping.

The plan is redone every 15 minutes, whenever the prices, the gas price or the switch change, and as soon as the solar power or the battery crosses one of its levels.

## Acting

The integration sets the heat source switch only while **`switch.heat_source_planner_control`** is on. It is off after installing; its state, the mode and a manual hold survive restarts.

- It sets only the heat source switch, never the heat demand.
- **`select.heat_source_planner_mode`**: `auto` follows the plan's choice for now (which keeps the minimum run times and the margin, so it does not flap); `heat_pump` or `gas_boiler` force that source.
- **A manual change wins.** When you, or anything else, flip the heat source switch while *Control* is on, the integration leaves it alone for 2 hours (*Behaviour*), then follows the plan again. Choosing a mode ends the wait early. Its own changes are told apart from yours.
- **The controller wins when it runs on its own.** While the *Controller running on its own* sensor is on (for example while the controller hands control back after losing contact with Home Assistant), the switch is left alone. While contact is lost the switch is unavailable anyway: the state is `no_switch`.
- **No data, no change.** Without a recommendation (no price, no COP) it does nothing.
- **Grid lost → gas.** With a *Grid connection* sensor set: when the grid has been gone for 5 minutes it switches to gas, whatever the plan or the battery level. Short drops do not count. Gas stays until the grid has been back for 30 minutes without a drop; then the plan decides, so the heat pump returns only if it is the cheaper source. By default this also beats a manual change and the mode *Heat pump* (*Behaviour*, so the heat pump does not empty the battery); the controller running on its own still wins. An unavailable grid sensor is not taken for a lost grid.
- **Heat pump error → gas.** With *Heat pump error sensors* set: when any of them has reported a problem for 5 minutes, it switches to gas, whatever the plan, the sun, a manual change or the mode. Gas stays until none has reported a problem for 30 minutes; then the plan decides. Only the controller running on its own and a lost grid come first.
- **Backup heater → gas.** With *Backup heater sensors* set: when the backup heater (resistive, COP 1) has run for 10 minutes, it switches to gas for at least 2 hours, then the heat pump may try again.
- **No switching during a defrost.** With a *Defrost sensor* set: a change for the plan or the mode waits until the defrost is over. An error or a lost grid does not wait.
- **`sensor.heat_source_planner_control_state`** says what it does: `off`, `following_plan`, `forced`, `manual_hold` (with `hold_until`), `failover`, `grid_lost` (with `grid_lost_since`, `grid_back_since`), `heat_pump_error` (with `heat_pump_error_since`, `heat_pump_ok_since`), `backup_heater` (with `backup_heater_since`), `defrost`, `no_data`, `no_switch`; with `last_action` and when. The diagnostics file has the last 20 actions.

## Entities

| Entity | What it shows |
|---|---|
| `sensor.heat_source_planner_recommended_source` | `heat_pump` or `gas_boiler`, with `reason` (`battery_low`, `cheaper`, `sun`, `preferred`, `margin`, `min_run_time`, `no_data`), `sun` (the sun shines enough now), `battery_low`, what runs now and since when, and `missing` (`electricity_price`, `cop`) when there is no recommendation |
| `sensor.heat_source_planner_last_switch_reason` | to which source the last switch went and why, in words (*Gas: cheaper*, *Heat pump: enough sun*, *Gas: grid lost*, *Heat pump: changed by hand*), with `source`, `reason` and `at`. It changes only at a switch: its history is a log of them. Unknown until the first one |
| `sensor.heat_source_planner_cheaper_by` | how much cheaper the cheaper source is now, in % of the dearer one (100 % = free), at the buy price, with attribute `source`: *gas 31 % cheaper* |
| `number.heat_source_planner_prefer_heat_pump_up_to` | the heat pump counts as cheaper while it costs at most this % more than gas (0-100, survives restarts) |
| `number.heat_source_planner_solar_start`, `..._solar_stop` | the heat pump runs on sun from this solar power (2 kW) until it falls below the stop (1.5 kW). Only with a solar sensor set |
| `number.heat_source_planner_battery_start`, `..._battery_stop` | the heat pump does not start on the sun below this battery level (50 %); a run on the sun ends below the stop (30 %). Only with a battery sensor set |
| `binary_sensor.heat_source_planner_heat_pump_preferred` | on when the heat pump is recommended |
| `sensor.heat_source_planner_heat_pump_heat_cost`, `..._gas_boiler_heat_cost` | cost of a kWh of heat now |
| `sensor.heat_source_planner_electricity_price` | the buy price now |
| `sensor.heat_source_planner_cop` | COP now (`..._cop_heating` on installs from before 0.4.0) |
| `sensor.heat_source_planner_break_even_cop`, `..._break_even_price` | the COP, or the electricity price, at which both sources cost the same |
| `sensor.heat_source_planner_next_change` | when the plan expects the other source, with which and why |
| `sensor.heat_source_planner_plan` | number of planned switches; attribute `plan` with the rows below |

Each plan row:

```yaml
- start: "2026-11-28T14:00:00+02:00"
  end: "2026-11-28T14:15:00+02:00"
  source: heat_pump
  reason: sun
  buy: 1.3138
  sell: 0.9
  outdoor_temp: 4.5
  cop: 3.74
  heat_pump_cost: 0.3513    # per kWh of heat, at the buy price
  gas_boiler_cost: 0.3337
  cheaper: gas_boiler       # at the buy price: the sun is why it is the heat pump
  cheaper_by: 5.0           # % of the dearer source
  sun: true                 # measured: only in the row of now
  battery_low: false        # measured: only in the row of now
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

[`examples/dashboards/heat-plan.yaml`](examples/dashboards/heat-plan.yaml) is an [apexcharts-card](https://github.com/RomRider/apexcharts-card) with both costs, the chosen source as bars and how much cheaper the heat pump is (below zero: gas).
