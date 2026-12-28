# A window in a waveguide

A plug of PTFE, 12 mm thick, across a WR-90 waveguide (22.86 mm x 10.16 mm), solved from 8 to 12 GHz
with `electromagnetic_waves` (module `omphys-rf`, in the repository only for now) and `omphys sweep`.
The plug is half a wavelength thick at 9.735 GHz: there nothing comes back.

```bash
omphys validate examples/rf/waveguide_window/model.yaml   # ... sweep: 7 point(s): f (7 values), product
omphys run examples/rf/waveguide_window/model.yaml        # 10 GHz: S11 0.0610, S21 0.9981
omphys sweep examples/rf/waveguide_window/model.yaml      # results/waveguide_window/point_000 ... point_006, sweep.csv
python examples/rf/waveguide_window/compare.py            # the table below
python examples/rf/waveguide_window/plot.py results/figures   # the figures of the tutorial (needs matplotlib)
```

The tutorial [A window in a waveguide](../../../docs/tutorials/waveguide-window.md) builds this model
step by step, with the choice of the mesh and the theory.

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Width and height of the guide | a, b | 22.86 mm, 10.16 mm |
| Thickness of the plug | d | 12 mm |
| Air before and after it | l1, l2 | 12 mm, 12 mm |
| Relative permittivity of the plug | ε | 2.1, without losses (round value for PTFE) |
| Mesh size | h | 2.5 mm (3757 cells, 4.5 per wavelength in the plug at 12 GHz) |

## Results

Against the theory of transmission lines, which is exact here (`compare.py`), measured on 2026-12-28,
7 points in 49 s (96 s with the computer busy), one process and 0.5 GB:

| f [GHz] | S11, modulus | line | S21, modulus | line | error of S11 | error of S21 |
| --- | --- | --- | --- | --- | --- | --- |
| 8 | 0.4751 | 0.4751 | 0.8799 | 0.8799 | 5.4e-5 | 7.6e-5 |
| 9 | 0.1897 | 0.1897 | 0.9818 | 0.9818 | 6.9e-5 | 1.5e-4 |
| 9.5 | 0.0578 | 0.0578 | 0.9983 | 0.9983 | 6.5e-5 | 1.9e-4 |
| 9.75 | 0.0035 | 0.0035 | 1.0000 | 1.0000 | 5.8e-5 | 2.1e-4 |
| 10 | 0.0610 | 0.0610 | 0.9981 | 0.9981 | 5.1e-5 | 2.2e-4 |
| 11 | 0.2466 | 0.2465 | 0.9691 | 0.9691 | 1.1e-4 | 3.0e-4 |
| 12 | 0.3604 | 0.3601 | 0.9328 | 0.9329 | 3.3e-4 | 4.4e-4 |

The errors are distances between complex numbers, so they include the phase.
`modules/rf/tests/integration/test_rf_tutorial.py` checks every point.
