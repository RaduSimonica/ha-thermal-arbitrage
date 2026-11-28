# Heat Source Planner for Home Assistant

Heat with the heat pump or with the gas boiler, whichever gives the cheaper kWh of heat, now and for the rest of today and tomorrow.

- **Honest cost of heat:** heat pump = electricity price / COP (from the outdoor temperature), gas boiler = gas price / efficiency. Space heating and hot water (DHW) are compared separately, because hot water lowers both the COP and the boiler's efficiency.
- **Any electricity price:** a price series (for example [OPCOM PZU](https://github.com/RaduSimonica/ha-opcom-pzu)'s *Upcoming prices*, 15-minute intervals) or two sensors with the current buy and sell price (a fixed tariff).
- **Solar surplus:** energy that would go to the grid is priced at the sell price, so the heat pump runs on the sun when that pays.
- **A plan you can chart:** one row per interval for the rest of today and tomorrow, using the hourly weather forecast, the solar forecast from the Energy dashboard and the house's usual load. It keeps minimum run times and a margin, so it does not flap.

> **Beta, advice only.** This version never switches anything: it recommends a source and shows a plan. Acting on a heat source switch, a grid-loss failover and a hot-water boost are next (see the [roadmap](ROADMAP.md)). Please report what you find in the [issues](https://github.com/RaduSimonica/ha-thermal-arbitrage/issues) and attach the diagnostics file (*Settings → Devices & services → Heat Source Planner → three dots → Download diagnostics*).

## Known limitations

- **The COP is a curve you set**, outdoor temperature against COP. The defaults are typical for a low-temperature floor heating system; replace them with your heat pump's data or with what you measure. Learning it from history is on the roadmap.
- **The gas price and the efficiency must be on the same basis.** Romanian invoices bill the gross calorific value (PCS); on that basis a condensing boiler reaches about 90 to 97 % (figures above 100 % are on the net basis). Hot water at about 70 °C barely condenses, hence the separate, lower default.
- **The surplus now is the export at the grid meter.** Energy going into a home battery is not counted as surplus. In the forecast, a battery (if you set its sensor and capacity) takes the expected surplus first until it is full.
- **The forecast surplus is an estimate:** solar forecast minus the house's average load for that hour of the day (weekdays and weekends apart, last four weeks). The house load includes the heat pump and the car, as measured.
- **Without a weather entity** the plan uses the outdoor temperature of now for every hour.
- **Grid losses and hot-water demand are events**, not in the plan.

## Install

HACS → Custom repositories → add this repository as *Integration* → install → restart. Then *Settings → Devices & services → Add integration → Heat Source Planner*.

**Snapshots:** new things first appear as pre-releases (`vX.Y.Z-snapshot.N`). To try them, open the repository in HACS, menu → *Show beta versions*, then update.

## Setup

1. **Electricity prices:** a sensor with a `prices` attribute ([price series contract](https://github.com/RaduSimonica/ha-opcom-pzu/blob/main/docs/price-series.md)), or a buy price sensor and an optional sell price sensor.
2. **Gas and heat pump:** gas price per kWh (a number, or a sensor such as an `input_number` you update with each invoice), boiler efficiency for heating and for hot water, COP curves (`-10: 2.2, 0: 3.2, 10: 4.4`), and the heat pump's electrical power while it runs.

Then *Configure*:

| Page | What it is for |
|---|---|
| **Sensors** | Heat source switch (read only for now: what runs and since when) and what its *on* means; outdoor temperature; weather entity (hourly forecast); grid power (negative = export, or tick *flip*); heat pump power; house power (learned for the forecast, needs long-term statistics); battery state of charge and capacity. All optional. |
| **Behaviour** | Minimum run times (30 min heat pump, 15 min gas), and the margin: switch only when the other source is cheaper by at least 10 % **and** 0.02 per kWh of heat. |

## How it decides

For each interval the cost of a kWh of heat is worked out for both sources. The electricity price for the heat pump is the **sell** price for the part of its power the surplus covers, and the **buy** price for the rest.

- **Now** uses what is happening now: the live outdoor temperature and the export at the grid meter (with the heat pump's own power added back, so it is not counted against itself).
- **The future** uses the forecasts: the hourly temperature and the solar forecast minus the house's usual load.
- The plan starts from the source that runs now (from the switch) and keeps it until the other is cheaper by the margin and the current one has run its minimum time.

The plan is redone every 15 minutes and whenever the prices, the gas price or the switch change.

## Entities

| Entity | What it shows |
|---|---|
| `sensor.heat_source_planner_recommended_source` | `heat_pump` or `gas_boiler`, with `reason` (`cheaper`, `solar_surplus`, `margin`, `min_run_time`, `no_data`), what runs now and since when, and which is cheaper for hot water |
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
  surplus_kw: 2.1
```

## Chart

[`examples/dashboards/heat-plan.yaml`](examples/dashboards/heat-plan.yaml) is an [apexcharts-card](https://github.com/RomRider/apexcharts-card) with both costs, the chosen source as bars and the expected surplus.
