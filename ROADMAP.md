# Roadmap

Each step is a snapshot release tested on a real installation before the next.

| Step | What | Status |
|---|---|---|
| 1 | **Cost of heat and plan, advice only:** both costs, recommended source, break-even, plan for today and tomorrow with the weather forecast, example card | 0.1.0 |
| 2 | **How much cheaper:** a sensor that says which source is cheaper to run now and by how much, e.g. *gas 50 % cheaper than the heat pump*, or on a sunny day *heat pump 100 % cheaper* (runs on surplus, essentially free); the same per plan row for the chart | 0.2.0 |
| 3 | **Acting:** an opt-in switch (off by default) that sets the heat source switch from the plan; a mode select (`auto` / force heat pump / force gas boiler); a manual flip holds for a while; respect the controller's own failover | 0.3.0 |
| 4 | **Grid-loss failover:** grid lost longer than 5 min → gas, whatever the battery; back to the heat pump after 30 min of stable grid if it is the cheaper source (both delays configurable). Also: a simpler decision, the heat pump while the sun shines and otherwise the cheaper source, with no solar forecast and no battery model, and a slider to prefer the heat pump | 0.4.0 |
| 5 | **Heat pump health:** heat pump in error for a while → gas, back only after the error has been clear for a while (like the grid-loss failover); backup heater for a while → gas for a while; no switching during defrost. Also: battery start and stop levels for the sun rule and the sun's start and stop levels as sliders | 0.5.0-snapshot.5 |
| 6 | **Learn the COP** from the heat pump's own history (heat out, electricity in, outdoor temperature). A measured COP sensor already fits the curve's level (0.2.0); this would learn its shape | 0.6.0 |
| 7 | **Hot-water boost:** gas makes hot water fast when the tank is low and in use, then hands back. Needs a valve that lets the controller send hot water demand to the gas boiler, which is not installed yet | later |
| 8 | **Pre-heating:** move heating to cheap hours within comfort limits | idea |
| 9 | **Financial battery:** the summer export credit at the supplier (YellowGrid) pays the winter bills and is not withdrawn, so the grid works like a battery that stores money. Track the balance (exports at the sell price minus imports at the buy price, from the Energy dashboard, corrected from the invoices), estimate the bills still to come until spring, and treat what is left over as a budget for burning less gas. The budget pays only the heat pump's extra cost over gas, and is spread over the rest of the heating season by heating demand, so December does not use what January needs. It sets *Prefer heat pump up to* by itself: high while the budget is ample, down to 0 % when it is used up | idea |
| – | **Heat pump only above a temperature** (capacity bivalence point): below it, gas whatever the cost, for when the heat pump cannot keep the house warm. Wait for a cold week to see whether it is needed | idea |

## Smaller improvements

Done in 0.2.0: a clearer price setup, the sensors in the first setup, saying what is missing (attribute and repair issue), and a measured COP that the curve is fitted to (a first part of step 6).
