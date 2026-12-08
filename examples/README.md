# Examples

Ready-to-run models grouped by field (`thermal/`, `electrical/`, `mechanical/`,
`biomedical/`, ...). Each example is a folder with the YAML model, its geometry
and a short README explaining what it shows.
| Example | What it shows |
| --- | --- |
| [`thermal/steel_wall`](thermal/steel_wall/README.md) | Steady conduction with fixed temperature and convection, against the 1D analytical solution. |
| [`thermal/copper_slab`](thermal/copper_slab/model.yaml) | Transient conduction with fixed temperature and convection: a 10-minute warm-up, written every minute. |

```bash
uv run omphys validate examples/thermal/copper_slab/model.yaml
omphys run examples/thermal/steel_wall/model.yaml   # needs the FEM engine (conda, Docker or WSL2)
omphys run examples/thermal/copper_slab/model.yaml  # transient: an XDMF time series
```

`omphys run` writes the fields (XDMF, open in ParaView) and `manifest.json` to
`results/<model name>/` next to the model file, or to the folder given with `-o`.
