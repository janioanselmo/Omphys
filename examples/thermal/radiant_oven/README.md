# Radiant oven: a heater radiating to a load

A 2D cross-section (per metre of depth) of a small oven: firebrick walls 20 mm thick
around a 400 mm square cavity, a steel heater plate near the top giving 2 kW per metre,
and a ceramic load near the bottom. The heater, the load and the inner faces of the
walls form one closed radiation enclosure (`surface_to_surface`, ADR 0022): every
surface exchanges radiation with every other surface it sees, and the vacuum between
them is not meshed. The outside of the walls loses heat to air at 20 °C by convection.

```bash
python examples/thermal/radiant_oven/make_step.py   # writes oven.step (needs Gmsh)
omphys run examples/thermal/radiant_oven/model.yaml     # steady state
omphys run examples/thermal/radiant_oven/warm_up.yaml   # two hours of warm-up
```

What it shows:

- **One patch per facet** (the default `patches: facets`): the irradiation varies along
  each surface (the load's top, facing the heater, receives more than its sides), and
  so does the temperature of the load, which is heated by radiation only.
- **Energy balance.** At steady state the load and the heater neither gain nor lose
  heat in all: the net radiation of the load sums to zero, the heater's equals its
  2 kW per metre, and the cavity's net radiation sums to zero (a closed enclosure);
  `heat_flow` on the outer walls carries the 2 kW per metre to the air. The run prints
  the enclosure's summary (patches, view factors, corrections, cache) and writes it to
  `manifest.json` under `engine.nonlocal`.
- **Cache.** A second run reads the view factors from `results/radiant_oven/cache/`.

For large meshes, group the facets with `surface_to_surface: {patches: {size: 50 mm}}`
under `discretization` (fewer patches, same view factor time).

**Warm-up (`warm_up.yaml`).** The same oven with densities and heat capacities, starting
at 20 °C when the heater is switched on, followed for 2 h with Crank-Nicolson steps of
30 s (under a minute serial). Probes at six points give the temperatures every 15 min in
`examples/thermal/radiant_oven/results/radiant_oven_warm_up/warm_up_heat_probes.csv`; after 2 h the heater is at
616 K and the load's centre at 372 K, still far from the steady state. An independent
reference solution agrees within its own mesh spread
(`benchmarks/validation/radiant_oven_reference`).
