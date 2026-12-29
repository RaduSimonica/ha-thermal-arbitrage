# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/).

## [0.5.0-snapshot.5] - 2026-12-29

### Added
- **`sensor.heat_source_planner_last_switch_reason`: why the heat source last changed**, in words: *Heat pump: enough sun*, *Gas: cheaper*, *Gas: battery low*, *Gas: grid lost*, *Heat pump: changed by hand*. It changes only at a switch, so its history is a log of them; `reason` of *Recommended source* is about now and moves on. With attributes `source`, `reason` and `at`. A change by hand (or by another automation) counts also while *Control* is off. It survives a restart, and is unknown until the first switch.

## [0.5.0-snapshot.4] - 2026-12-26

### Fixed
- **No more quick switches between gas and the heat pump when it starts or stops.** A live COP sensor falls to 1 or 2 at those moments, and one such reading sent the house to gas; the next start did it again. The planner now uses the median over the last 3 hours of running, without the first 15 minutes after each start, and the curve until there are 30 minutes of readings. It survives a restart. The diagnostics show the live and the used value.
- **A low battery no longer stops a heat pump that is cheaper than gas.** Below *Battery start* the heat pump could not come back for hours, even when it won at the buy price.
- **A manual change survives a restart:** the hold (2 h) goes on after Home Assistant restarts. Before, a restart ended it and the plan took over at once.
- **The plan returns as soon as a manual hold or a minimum run time ends**, not at the next quarter hour (up to 15 minutes late before).
- **A restart, or the switch reconnecting, does not start the minimum run time again:** the integration remembers since when the source really runs.

### Changed (breaking)
- ***Battery start* and *Battery stop* now limit only the sun rule.** With a low battery the heat pump does not run just because the sun shines, but it does when it is the cheaper source (*Prefer heat pump up to* counts). Before, a low battery always meant gas. The minimum run time now holds here too. A lost grid still means gas.
- The default minimum run times are 120 min for the heat pump (was 30) and 60 min for gas (was 15). Values you have saved stay: change them under *Configure → Behaviour*.

### Changed
- *Battery start* and *Battery stop* exist only while a *Battery charge* sensor is set, and *Solar start* and *Solar stop* only while a *Solar power* sensor is set. Before, they were there without one and changed nothing.

## [0.5.0-snapshot.3] - 2026-12-01

### Changed
- *Solar start* and *Solar stop* go up to 5 kW (was 20 kW), so the slider is easier to set.

## [0.5.0-snapshot.2] - 2026-12-01

### Added
- **The battery comes first:** with a *Battery charge* sensor set (*Configure → Sensors*), the heat pump does not start below `number.heat_source_planner_battery_start` (50 %) and, while it runs, goes to gas below `number.heat_source_planner_battery_stop` (30 %), at once, also before its minimum run time. It beats the sun, the price and the preference (a forced mode, a manual change, a defrost and the safety rules still come first). Reason `battery_low`; *Recommended source* and the plan rows get `battery_low`.
- The solar power and the battery are followed as they change: the integration decides again as soon as one crosses a level, not at the next quarter hour.

### Changed (breaking)
- **The sun's start and stop levels are number entities:** `number.heat_source_planner_solar_start` (2 kW) and `number.heat_source_planner_solar_stop` (1.5 kW, was 75 % of the start), changed on the fly from a dashboard. *There is sun from* leaves the *Behaviour* page; its value becomes the first *Solar start* (and 75 % of it the first *Solar stop*).
- The diagnostics list all number values under `numbers` (was `prefer_heat_pump_pct`).

## [0.5.0-snapshot.1] - 2026-11-30

### Added
- **Heat pump error → gas** (while *Control* is on): with *Heat pump error sensors* set (one or more, e.g. ESPAltherma's indoor and outdoor error codes), the integration switches to gas when any of them has reported a problem for 5 minutes: on, a number other than 0, or a text other than *Normal*/*OK*/*Online*. It beats the plan, the sun, a manual change and a forced heat pump; only the controller running on its own and a lost grid come first. Gas stays until none has reported a problem for 30 minutes. An unavailable sensor does not count.
- **Backup heater → gas**: with *Backup heater sensors* set (e.g. ESPAltherma's backup heater steps), a backup heater that has run for 10 minutes means gas for at least 2 hours (it heats at COP 1, so gas is cheaper and cleaner), then the heat pump may try again.
- **No switching during a defrost**: with a *Defrost sensor* set, a change for the plan or the mode waits until the defrost is over. An error or a lost grid does not wait.
- The four delays on the *Behaviour* page. Control states `heat_pump_error`, `backup_heater` and `defrost`, with `heat_pump_error_since`, `heat_pump_ok_since` and `backup_heater_since`; the events in the action log and the diagnostics.

## [0.4.0] - 2026-11-29

A much simpler decision and a grid-loss failover. The heat pump runs while the sun shines; otherwise the cheaper source, with a slider to prefer the heat pump up to a percentage dearer. No solar forecast, no battery model.

### Added
- **Grid-loss failover** (while *Control* is on): with a *Grid connection* sensor set (and the state that means connected, default `grid`), the integration switches to gas when the grid has been gone for 5 minutes, whatever the plan or the sun. Gas stays until the grid has been stable for 30 minutes (a drop restarts the wait); then the plan decides again. Both delays on the *Behaviour* page; it wakes up at those moments, not at the next quarter hour. *Behaviour → A lost grid beats a manual change and a forced heat pump* (on by default). Control state `grid_lost`, with `grid_lost_since` and `grid_back_since`; grid events in the action log and the diagnostics.
- **`number.heat_source_planner_prefer_heat_pump_up_to`** (0 % by default, survives restarts): the heat pump counts as cheaper while it costs at most this much more than gas, to burn less gas for a little money. Reason `preferred`. At a buy price of 1.31 and 15 % it runs from a COP of about 3.4, so on mild days without sun too.
- Entities that the integration no longer has are removed from the entity registry at start-up instead of staying as unavailable.

### Changed (breaking)
- **While there is sun the heat pump runs, whatever the cost (greedy, to burn as little gas as possible); otherwise the cheaper source at the buy price.** Sun = *Solar power* at least *There is sun from* (2 kW, *Behaviour*), until it falls below 75 % of that, so a cloud does not flip it. The sun is measured now: the plan for the coming hours assumes none. The reason is `sun` (was `solar_surplus`); *Recommended source* and the plan rows get `sun`.
- **The margin applies only to going to the heat pump by price.** Gas comes back as soon as it is cheaper (after the minimum run time), also when the sun goes. Before, a heat pump within 10 % of gas kept running.
- The heat pump's electricity is always the buy price: costs, *Cheaper by* and break-even are at the buy price.
- **Removed:** the surplus (grid power, heat pump power, battery state of charge and power), the solar forecast from the Energy dashboard, the learned house load and the battery simulation, with the settings *Grid power*, *flip*, *Heat pump power*, *House power*, *Battery state of charge*, *capacity*, *reserve*, *Battery power* and the heat pump's typical power. `sensor.heat_source_planner_surplus` is gone; the plan rows lose `surplus_kw` and `electricity`. The integration no longer needs the recorder.
- **Hot water is no longer compared.** The decision is for space heating only and the heating controller does not switch hot water apart, so the hot water curve, the boiler's hot water efficiency, the measured hot water COP and the sensors `heat_pump_dhw_cost`, `gas_boiler_dhw_cost`, `dhw_cheaper_by` and `cop_dhw` are gone (with `dhw_cheaper` and the hot water fields of the plan rows). The COP sensor is now called *COP* (`sensor.heat_source_planner_cop` on new installs; existing ones keep their entity ID).
- Removed settings are dropped when the options are saved; removed entities disappear at start-up.

Why: the solar forecast was too far off to plan on (twice too low on 29 Nov 2026, and the next day's forecast fell from 31 to 22 kWh within five hours, so a planned heat pump run appeared and disappeared), and the battery model added guesses on top. Over 26-29 Nov 2026 the sun rule would have run the heat pump 4-6.5 hours on each sunny day; at about COP 3 on YellowGrid that is some 20 % cheaper than gas when the sun would have been exported and some 30 % dearer when it would have charged the battery for the evening.

## [0.3.0] - 2026-11-28

The integration can now set the heat source itself, but only after you turn on its *Control* switch (off by default).

### Added
- **Acting.** `switch.heat_source_planner_control` (off by default) lets the integration set the heat source switch from the plan; `select.heat_source_planner_mode` follows the plan (`auto`) or forces a source. Both survive restarts. It never touches the heat demand.
- **A manual change wins:** a flip by anyone else starts a wait (2 h by default, *Behaviour*), then the plan takes over again; choosing a mode ends it. The integration's own changes are told apart from manual ones, also when the device confirms them late.
- **The controller wins when it runs on its own:** optional *Controller running on its own* sensor (for example the controller's failover after losing contact with Home Assistant); while it is on, the switch is left alone. No recommendation, no change.
- `sensor.heat_source_planner_control_state` (what it does now, the last action, `hold_until`), and the last 20 actions in the diagnostics.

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
