# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/).

## [0.1.0-snapshot.1] - 2026-11-27

First snapshot: advice only, the integration never switches anything.

### Added
- Cost of a kWh of heat from the heat pump (electricity price / COP) and from the gas boiler (gas price / efficiency), for space heating and for hot water separately.
- Electricity prices from a price series sensor (e.g. OPCOM PZU *Upcoming prices*) or from two sensors with the current buy and sell price (a fixed tariff).
- Gas price as a number or a sensor; boiler efficiency for heating and for hot water; editable COP curves against the outdoor temperature.
- Surplus from a grid power sensor: export is priced at the sell price for the part of the heat pump it covers.
- Plan for the rest of today and tomorrow (`plan` attribute, one row per interval) with the hourly weather forecast, the solar forecast from the Energy dashboard and the house's learned load, keeping minimum run times and a margin so it does not flap.
- Sensors: recommended source and reason, cost of heat from each source, electricity price used, COP, break-even COP and price, surplus, next change, plan. Binary sensor: heat pump preferred.
- Example ApexCharts card, diagnostics, English and Romanian translations.
