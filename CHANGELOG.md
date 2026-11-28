# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/).

## [0.3.0-snapshot.2] - 2026-11-28

### Changed
- The controller sensor is now called *Controller running on its own*, and its text says what it is: on while the heating controller runs by itself (e.g. after losing contact with Home Assistant, until it hands control back).

### Fixed
- A heat source change the integration made itself could be taken for a manual one (and start a 2 h wait) when the device confirmed it late, after Home Assistant had dropped the command's context (ESPHome on weak Wi-Fi). A change to exactly the state just requested, within 60 s, now counts as the integration's own.

## [0.3.0-snapshot.1] - 2026-11-28

### Added
- **Acting.** `switch.heat_source_planner_control` (off by default) lets the integration set the heat source switch from the plan; `select.heat_source_planner_mode` follows the plan (`auto`) or forces a source. Both survive restarts.
- **A manual change wins:** a flip by anyone else starts a wait (2 h by default, *Behaviour*), then the plan takes over again; choosing a mode ends it.
- **The controller wins when it runs on its own:** optional *Controller running on its own* sensor (for example the controller's failover after losing contact with Home Assistant); while it is on, the switch is left alone.
- `sensor.heat_source_planner_control_state` (what it does now, the last action), and the last 20 actions in the diagnostics.

## [0.2.0] - 2026-11-28

Still advice only: the integration never switches anything.

### Added
- **How much cheaper:** `sensor.heat_source_planner_cheaper_by` and `..._dhw_cheaper_by`, the cheaper source's advantage in % of the dearer one (100 % = free), with attribute `source` and an icon that follows it. Plan rows get `cheaper`, `cheaper_by` and `dhw_cheaper_by`; the example card a dashed line for it; the README a tile that reads *Gas boiler · 31 %*.
- **Measured COP.** Two optional sensors (space heating, hot water), for example the heat pump's COP of today. The COP now is the measured one; for the coming hours the curve is scaled so it passes through it (the shape from the curve, the level from the heat pump, at most a factor 2 either way). Without any temperature the measured COP is used for every interval. Readings outside 0.5 to 15 (0 after midnight, start-up spikes) are ignored.
- **The first setup asks for the sensors** too, after the gas and heat pump page, so it ends with a working plan. All are optional and stay under *Configure*.
- **Says what is missing:** attribute `missing` on *Recommended source* (`electricity_price`, `cop`), and a repair issue when nothing can give a COP (no outdoor temperature, weather entity or measured COP).
- **Battery reserve** and **battery power** settings (Sensors page).

### Changed
- **Sun going into the battery counts as surplus on a day the battery fills anyway**: it would only have been exported later, so it is worth the sell price, not the buy price. The forecast follows the battery through the day (and the night, down to the reserve) to tell. On a day it does not fill, the sun is kept for the evening as before. Now: the battery's charging power counts as surplus on such a day.
- The gas and heat pump page asks only for what every user knows (gas price, boiler efficiencies). The heat pump's efficiency curves and power sit in a collapsed *Advanced: heat pump* section, with the defaults filled in and texts that say what they mean in plain words.
- The gas boiler's costs and the break-even COP are shown even when the heat pump's cost is unknown (they do not depend on the COP).
- Clearer price setup: the menu says *Price series* (dynamic tariff) or *Price sensors* (fixed tariff); a single-price sensor picked as a series points to *Price sensors*; the price sensors page explains how to create two Number helpers when there are none.

### Fixed
- The learned house load included the heat pump, so the forecast surplus was too low (on the first cold days the heat pump was half of the house's use). It is now the house minus the heat pump power sensor.

## [0.1.0] - 2026-11-28

First release: advice only, the integration never switches anything.

### Added
- Cost of a kWh of heat from the heat pump (electricity price / COP) and from the gas boiler (gas price / efficiency), for space heating and for hot water separately.
- Electricity prices from a price series sensor (e.g. OPCOM PZU *Upcoming prices*) or from two sensors with the current buy and sell price (a fixed tariff).
- Gas price as a number or a sensor; boiler efficiency for heating and for hot water; editable COP curves against the outdoor temperature.
- Surplus from a grid power sensor: export is priced at the sell price for the part of the heat pump it covers.
- Plan for the rest of today and tomorrow (`plan` attribute, one row per interval) with the hourly weather forecast, the solar forecast from the Energy dashboard and the house's learned load, keeping minimum run times and a margin so it does not flap.
- Sensors: recommended source and reason, cost of heat from each source, electricity price used, COP, break-even COP and price, surplus, next change, plan. Binary sensor: heat pump preferred.
- Example ApexCharts card, diagnostics, English and Romanian translations.
