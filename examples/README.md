# Examples

Ready-to-run models grouped by field (`thermal/`, `electrical/`, `mechanical/`,
`biomedical/`, ...). Each example is a folder with the YAML model, its geometry
and a short README explaining what it shows.
| Example | What it shows |
| --- | --- |
| [`thermal/copper_slab`](thermal/copper_slab/model.yaml) | Transient conduction with fixed temperature and convection. Validates now; runs from phase 1, task 10. |

```bash
uv run omphys validate examples/thermal/copper_slab/model.yaml
```
