# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/).

## [0.2.0-snapshot.2] - 2026-11-28

### Changed
- The gas and heat pump page asks only for what every user knows (gas price, boiler efficiencies). The heat pump's efficiency curves and power sit in a collapsed *Advanced: heat pump* section, with the defaults filled in and texts that say what they mean in plain words.

## [0.2.0-snapshot.1] - 2026-11-28

### Added
- **Measured COP.** Two optional sensors (space heating, hot water), for example the heat pump's COP of today. The COP now is the measured one; for the coming hours the curve is scaled so it passes through it (the shape from the curve, the level from the heat pump, at most a factor 2 either way). Without any temperature the measured COP is used for every interval. Readings outside 0.5 to 15 (0 after midnight, start-up spikes) are ignored.
- **The first setup asks for the sensors** too, after the gas and heat pump page, so it ends with a working plan. All are optional and stay under *Configure*.
- **Says what is missing:** attribute `missing` on *Recommended source* (`electricity_price`, `cop`), and a repair issue when nothing can give a COP (no outdoor temperature, weather entity or measured COP).

### Changed
- The gas boiler's costs and the break-even COP are shown even when the heat pump's cost is unknown (they do not depend on the COP).
- Clearer price setup: the menu says *Price series* (dynamic tariff) or *Price sensors* (fixed tariff); a single-price sensor picked as a series points to *Price sensors*; the price sensors page explains how to create two Number helpers when there are none.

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
