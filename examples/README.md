# Examples

Ready-to-run models grouped by field (`thermal/`, `electrical/`, `mechanical/`,
`biomedical/`, ...). Each example is a folder with the YAML model, its geometry
and a short README explaining what it shows.
| Example | What it shows |
| --- | --- |
| [`thermal/steel_wall`](thermal/steel_wall/README.md) | Steady conduction with fixed temperature and convection, against the 1D analytical solution. |
| [`thermal/pipe_insulation`](thermal/pipe_insulation/README.md) | Axisymmetric (r, z) model of a pipe's insulation with convection, against the radial analytical solution. |
| [`thermal/layered_plate`](thermal/layered_plate/README.md) | Two-layer plate from a STEP file: regions from CAD solid names, boundaries by plane, against the analytical solution. |
| [`thermal/copper_slab`](thermal/copper_slab/model.yaml) | Transient conduction with fixed temperature and convection, written every minute for 10 minutes; copper reaches steady state within the first step (the tutorial shows how to watch the warm-up). |

| [`electric/busbar`](electric/busbar/README.md) | Stationary electric currents in a copper busbar with 10 mV between its ends: the boundary `current` against Ohm's law (R = L/(σA)). |
| [`species/reactive_channel`](species/reactive_channel/README.md) | Steady transport along a channel with plug flow, dispersion and first-order decay, SUPG on: outlet concentration and molar flows against the closed form. |

```bash
uv run omphys validate examples/thermal/copper_slab/model.yaml
omphys run examples/electric/busbar/model.yaml        # electric currents: 298 A for 10 mV
omphys run examples/species/reactive_channel/model.yaml  # species: c = 0.3686 mol/m^3 at the outlet
omphys run examples/thermal/steel_wall/model.yaml   # needs the FEM engine (conda, Docker or WSL2)
omphys run examples/thermal/copper_slab/model.yaml  # transient: an XDMF time series
omphys run examples/thermal/layered_plate/model.yaml  # geometry from a STEP file
omphys run examples/thermal/pipe_insulation/model.yaml  # 2d_axisymmetric
```

`omphys run` writes the fields (XDMF, open in ParaView) and `manifest.json` to
`results/<model name>/` next to the model file, or to the folder given with `-o`.
