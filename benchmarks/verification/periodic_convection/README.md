# Rolls between two plates, with periodic sides

Is the heat carried by a flow with [periodic sides](../../../docs/theory/laminar-flow.md#periodic-flow),
solved in a coupled group, right?

Rayleigh-Bénard convection: a fluid (Boussinesq, Prandtl number 0.71) between a warm floor and a cold
ceiling, no slip on both, one pair of rolls in a cell as wide as the critical wavelength (wavenumber
3.117 by the height). `run_study.py` marches it from a disturbed conduction to the steady state, with
P3 velocities and P2 temperatures; the Nusselt number is the heat of the ceiling over that of
conduction. `spectral.py` solves the same steady equations by another method (stream function, Fourier
and Chebyshev collocation, Newton), with NumPy only.

```bash
python benchmarks/verification/periodic_convection/run_study.py --cells 8 12 16   # about 20 min
python benchmarks/verification/periodic_convection/spectral.py
```

Results of 2026-12-27, one process, `cells` along the height:

| Ra | 8 cells | 12 cells | 16 cells | Spectral | Difference | Clever and Busse (1974) | Difference |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2500 | 1.47158 | 1.47170 | 1.47172 | 1.47173 | -7·10⁻⁶ | 1.475 | -0.22 % |
| 5000 | 2.11005 | 2.11022 | 2.11024 | 2.11026 | -1·10⁻⁵ | 2.116 | -0.27 % |
| 10000 | 2.65213 | 2.65242 | 2.65247 | 2.65250 | -1·10⁻⁵ | 2.661 | -0.32 % |

The difference from the published numbers is not of the mesh: the spectral solution has it too.

**Published numbers:** R. M. Clever and F. H. Busse, *Transition to time-dependent convection*, J. Fluid
Mech. 65, 625-645, 1974, as quoted in Table III of [arXiv:1610.07114](https://arxiv.org/abs/1610.07114).
The paper itself was not consulted.
