# Radiant oven: a heater radiating to a load

A 2D cross-section (per metre of depth) of a small oven: firebrick walls 20 mm thick
around a 400 mm square cavity, a steel heater plate near the top giving 2 kW per metre,
and a ceramic load near the bottom. The heater, the load and the inner faces of the
walls form one closed radiation enclosure (`surface_to_surface`, ADR 0022): every
surface exchanges radiation with every other surface it sees, and the vacuum between
them is not meshed. The outside of the walls loses heat to air at 20 °C by convection.

```bash
python examples/thermal/radiant_oven/make_step.py   # writes oven.step (needs Gmsh)
omphys run examples/thermal/radiant_oven/model.yaml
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
