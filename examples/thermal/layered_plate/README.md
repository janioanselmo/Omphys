# Layered plate from a STEP file

An aluminium plate heated from below, under an insulation layer cooled by air.
The geometry is a STEP file with two named solids: the regions come from the
CAD solid names, the boundaries are selected by position (STEP faces rarely
carry names). It checks CAD import, unit conversion (the file is in mm) and
one material per region against a closed-form solution.

```bash
python examples/thermal/layered_plate/make_step.py          # (re)write layers.step; needs Gmsh
omphys cad examples/thermal/layered_plate/layers.step       # list solids and faces, in m
omphys run examples/thermal/layered_plate/model.yaml        # results in results/layered_plate/
```

`omphys run` prints, and `manifest.json` records (under `geometry`), which CAD
solids and faces became each region and boundary.

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Plate (CAD solid `AluminiumPlate`) | L₁ | 100 × 100 × 5 mm |
| Insulation (CAD solid `Insulation`) | L₂ | 100 × 100 × 20 mm |
| Conductivity of aluminium (pure, 300 K) | k₁ | 237 W/(m·K) |
| Conductivity of the insulation (illustrative) | k₂ | 0.04 W/(m·K) |
| Heat flux into the bottom face (z = 0) | q | 200 W/m² |
| Heat transfer coefficient on the top face (z = 25 mm) | h | 10 W/(m²·K) |
| Air temperature | T∞ | 20 °C |

## Analytical solution

The sides are insulated, so heat flows straight up and the temperature is
linear in each layer. In steady state all of q leaves through the top face:

```text
T(top)    = T∞ + q / h                       = 40 °C      (313.15 K)
T(bottom) = T(top) + q (L₂/k₂ + L₁/k₁)
          = 40 + 200 (0.5 + 0.0000211)       = 140.004 °C (413.154 K)
```

Linear (P1) elements reproduce a piecewise linear field exactly when the mesh
follows the interface (it does: the two solids are fragmented into a conforming
mesh), so `omphys run` gives 313.15 K to 413.154 K. The integration test
`modules/heat/tests/integration/test_heat_cad.py` checks a smaller version of this case.
