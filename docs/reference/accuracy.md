# Accuracy and limits, module by module

What each module was compared with, how far it was from the answer, and where not to use it.

## How to read it

- **Compared with.** *Exact*: a problem solved in closed form, or integrated on its own to many digits. *Manufactured*: a solution
  chosen beforehand; what counts is the order at which the error falls with the cells, 2 for degree 1 and 3 for degree 2.
  *Published*: values of other authors. *Program*: an independent program. *Measured*: an experiment, the only
  kind that tests the model and not just its solution. Few modules have it.
- **Difference** is measured, on the mesh of that case. *Limit* means only the largest difference that the automatic test accepts.
- **By hand** marks a case that is not run again when the program changes. The others run in the continuous integration.
- **Evidence** is *strong* with exact solutions and other programs or published values that agree, *fair* with little that is
  independent, and *weak* with an unexplained difference from measurements or an important use never tried.

### What you must do yourself

These numbers are of these cases, not of yours, and certify no design or treatment.

1. **Compare two meshes**, and in a transient two time steps, in the number you need. With the mesh level *Normal* a temperature in a pipe
   was off by 0.03 %, the peak stress beside a small hole by 5.5 % and a value inside a thin boundary layer by 18 %
   ([all the cases](../adr/0075-automatic-mesh-levels.md#measurements)).
2. **Use degree 2 for a solid that bends** (`discretization: {degree: 2}`). In a slender beam at *Normal*, degree 1, still the
   default, was off by 11 % and degree 2 by 0.10 %.
3. **Read the notes of the run and check your data.** No table here shows an error in a property you gave.

## Summary

| Module | Evidence | In one line |
| --- | --- | --- |
| [Heat](#heat-omphys-heat) | Strong | Agrees with exact solutions and with two other programs; no experiment |
| [Electric](#electric-omphys-electric) | Strong | Agrees with exact solutions and with another program; no experiment |
| [Solid](#solid-omphys-solid) | Strong | Agrees with exact solutions and with another program, also in buckling, large strains and motion; no experiment |
| [Species](#species-omphys-species) | Fair | The only other program compared is of the same family |
| [Your own equation](#your-own-equation-omphys-pde) | Strong | You must verify the equation that you write |
| [Flow](#flow-omphys-flow) | Strong | Agrees with published values and, in 3D, with another program; laminar only; no experiment |
| [Tissue](#tissue-omphys-bio) | Weak | The equations are right, also against another program; the comparison with an experiment misses by 20 % |
| [Chemistry](#chemistry-omphys-chemistry) | Fair | Agrees with Cantera; diluted species only; preview |
| [Battery](#battery-omphys-battery) | Fair | Compared with real cells: too warm at the end of the discharge; preview |
| [Couplings](#couplings-omphys-multiphysics) | Fair | Exact solutions, and private comparisons of Joule heating |
| [High frequency](#high-frequency-omphys-rf) | Strong for waveguides, fair for the rest | In development, in no release yet |
| [Co-simulation](#co-simulation-omphys-cosim) | Weak | Never tried with a fluid program; preview |

## Heat (`omphys-heat`)

**Evidence: strong.** Theory and all the tests: [heat transfer](../theory/heat-transfer.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Plate with convection, or with radiation, 2D | Manufactured | orders 2.09 (degree 1) and 3.10 (degree 2) | [convection](https://github.com/janioanselmo/Omphys/blob/main/modules/heat/tests/integration/test_heat_mms.py), [radiation](https://github.com/janioanselmo/Omphys/blob/main/modules/heat/tests/integration/test_heat_radiation.py) |
| Block with convection, 3D | Manufactured | orders 2.03 and 2.97 | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/heat/tests/integration/test_heat_mms.py) |
| Slab that cools, steps of 0.02 s | Exact (Fourier series) | 0.046 K in a fall from 400 to 300 K; 0.012 K with steps of 0.005 s | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/heat/tests/integration/test_heat_transient.py) |
| Pipe wall, heat flow, cells of 1 mm | Exact | 1.7·10⁻⁵ (degree 1), 2.1·10⁻¹⁰ (degree 2) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/heat/tests/integration/test_heat_boundary_flow.py) |
| Steel plate heated by a copper block, 3D, degree 2, cells of 4 mm | Programs (private tables; scikit-fem) | 0.007 K and 0.014 K, in a rise of 67 K; heat through a contact resistance, 1·10⁻⁶ | By hand: [plate](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/heat_plate_reference/README.md), [contact](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/heat_contact_reference/README.md) |
| Oven, radiation between surfaces, cells of 2.5 mm | Program (private tables) | up to 0.012 K at 650 K; heat flows, up to 0.012 %. With 10 mm, up to 0.13 K | By hand: [oven](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/radiant_oven_reference/README.md) |

**Limits**

- *Refused or absent:* melting as a moving front (latent heat goes in a table of heat capacity), radiation through a gas that absorbs, mirrors
  and surfaces that depend on the wavelength.
- *Radiation between surfaces:* what an obstacle hides is estimated with rays. With the default of 16 the three view factors tested
  were off by 0.0023, 0.0054 and 0.0043.
- *Weak:* latent heat with long steps. A wall that changed phase as it cooled was 1.17 K off with `backward_euler` and steps of 20 s, and 0.14 K with 2.5 s.
- *Not verified:* against an experiment.

## Electric (`omphys-electric`)

**Evidence: strong.** Theory and all the tests: [electric currents](../theory/electric-currents.md),
[electrostatics](../theory/electrostatics.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Currents, 2D and 3D | Manufactured | orders 2.00 and 3.02 (2D), 2.00 and 2.94 (3D) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/electric/tests/integration/test_electric_mms.py) |
| Current between coaxial cylinders, cells of 0.1 mm | Exact | 1.8·10⁻⁴ (degree 1), 4·10⁻⁸ (degree 2) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/electric/tests/integration/test_electric_analytic.py) |
| Voltage across the membrane of a cell, in time | Exact | 3.4·10⁻⁴ V of 1.35 V | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/electric/tests/integration/test_electric_eqs_schwan.py) |
| Disc capacitor with the field at its edges | Program (NGSolve) | on the finest mesh: capacitance 1.4·10⁻⁵; field at seven points, up to 0.23 %. On the coarsest: 3.9·10⁻⁴ and 5.3 % | By hand: [capacitor](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/capacitor_fringing_reference/README.md) |
| Force between eccentric cylinders, cells of 0.4, 0.2 and 0.1 mm | Exact | 1.8 %, 0.49 %, 0.13 % | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/electric/tests/integration/test_electrostatics_force.py) |

**Limits**

- *Refused or absent:* magnetic fields and induction, open space (draw a box around the model and compare two sizes), contacts in a
  monolithic group.
- *Weak:* the field at a sharp edge has no limit: it grows as the mesh is refined. Forces converge more slowly than potentials.
- *Not verified:* against an experiment.

## Solid (`omphys-solid`)

**Evidence: strong.** Theory and all the tests:
[solid mechanics](../theory/solid-mechanics.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Plane strain and 3D | Manufactured | orders 1.98 and 2.97, 1.93 and 2.92 | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_mms.py) |
| Beam with a load at its end, 8 elements (degree 1) and 2 elements (degree 2) through the height | Exact (Euler–Bernoulli) | 2.1 % too stiff; 0.06 % too soft | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_analytic.py) |
| Thick cylinder under pressure, stress at the bore | Exact (Lamé) | 1.1 % (degree 1), 0.021 % (degree 2); 0.79 % in 3D with flat facets | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_analytic.py) |
| Plate with a hole, cells of 0.25 mm | Program (NGSolve) | reaction 1.8·10⁻⁵; largest stress 0.051 %, stress at the side of the hole 0.20 %. With 1 mm: 0.75 % and 1.5 % | By hand: [plate](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/plate_hole_reference/README.md) |
| Steel block at the end of a slender arm of soft gel, contrast of stiffness up to 10¹² | The same with a contrast of 10⁴; exact (Euler–Bernoulli) | 4·10⁻⁷ of the displacement; 0.25 % | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_stiff_on_soft.py) |
| The same block, `formulation: mixed`, Poisson's ratio of the gel 0.3 to 0.5; and the block in motion, steps of 0.1 s and 10 s | The same with a contrast of 10⁴ | 9·10⁻⁷ of the displacement; in motion 3·10⁻⁶, contrast up to 10⁹ | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_stiff_on_soft.py) |
| The block in motion, `formulation: mixed`, contrast 10² to 10⁹, steps of 0.05 s and 5 s | The displacement form | 2·10⁻⁴ of the displacement with Poisson's ratio 0.3; 6·10⁻³ with 0.4999 | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_stiff_on_soft.py) |
| Frequencies of a beam, 3D, length 20 times the height | Exact (Euler–Bernoulli) | +0.11 % (first), −1.0 % (second, where that theory leaves out the shear) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_modes.py) |
| Rubber stretched 1.5 times | Exact | limit 10⁻⁸ | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_incompressible.py) |
| Buckling of a square plate, side 50 times the thickness | Exact (thin plate) | −2.8 %; −5.5 % at 25 times; −0.06 % extrapolated to a thin plate | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_plate_buckling.py) |
| Buckling of a pressed plate with a hole and of a narrow beam, 3D, cells as large as the thickness | Program (NGSolve) | load factors 0.51 % and 0.52 %; frequencies of the plate 0.23 %. With cells of 4 times the thickness: 11 % and 3 % | By hand: [solids](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/solid_open_reference/README.md) |
| Thin pipe under a fluid from outside, wall of 1/25, 1/50 and 1/100 of the radius | Exact (thin wall) | −0.19 %, −0.048 %, −0.012 % | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_following_pressure.py) |
| Frequencies of a thin ring under a fluid, wall of 1/100 of the radius, up to two thirds of the critical pressure | Exact (thin wall) | square of the frequency: −0.03 % (first mode), −0.06 % (with four waves) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/solid/tests/integration/test_solid_following_pressure.py) |
| The pipe of 1/25; a short one in 3D with its ends kept round, cells of 7 mm | Program (NGSolve) | 2·10⁻⁶ with cells of 1 mm; 0.25 % (0.65 % with 10 mm) | By hand: [solids](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/solid_open_reference/README.md) |
| Rubber tube blown up, bore +88 %, cells of a twentieth of the wall | Exact | displacement 5·10⁻⁷, stress 0.03 %, pressure 0.07 % | By hand: [solids](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/solid_open_reference/README.md) |
| Large strains: Cook's membrane, 1 mm; a bar twisted by 90° in 3D, 1.5 mm; Poisson's ratio 0.3 and 0.4999 | Program (NGSolve) | membrane: displacement 7·10⁻⁵, stress 0.04 %; bar: displacement 0.14 %, force 0.11 %, stress 0.34 %, but 3.0 % on an edge | By hand: [solids](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/solid_open_reference/README.md) |
| Motion: a struck membrane with damping, and a rubber beam that swings by 70 % of its length, steps of 0.125 ms and 0.5 ms | Program (NGSolve) | 0.32 % and 0.23 % of the largest displacement; with steps twice as long, 1.4 % and 1.0 % | By hand: [solids](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/solid_open_reference/README.md) |

**Limits**

- *Refused or absent:* parts that touch, open or slide (an `elastic_interface` is glue: it also pulls), plasticity, creep,
  fracture, beam and shell elements, materials with a grain, such as wood and composites.
- *Weak:* degree 1 in bending (above); the stress at a sharp inner corner has no limit and depends on the mesh.
- *Weak:* a nearly incompressible solid in motion (`formulation: mixed` with inertia): when a support moves or the body heats, the
  pressure of the first steps is off by up to 19 % and the reaction force by up to 4 %. The validation and the run warn.
- *Weak:* `pressure_direction: fixed` under a fluid, in a `buckling` step or in frequencies with `prestress: previous`, which was the
  only one up to version 1.6.3: a thin pipe pressed from outside buckles, and its first frequency reaches zero, at three
  quarters of the load found. The validation and the run warn. The default is now `follows_surface`, which gives the right one.
- *Refused:* `follows_surface`, also as the default, with a pressure that varies, or on a surface with a free edge.
- *Weak:* thin 3D parts: the critical load and the frequencies converge slowly with cells larger than the thickness (above).
- *Weak:* steel at the end of a slender arm of gel, in a coupled group and with `formulation: mixed` or `dynamics: dynamic`: off by
  1 % and more from a contrast of 10⁷, with no warning. Give the steel 10⁴ times the modulus of the gel. Solved on its own it is
  right (above).
- *Not verified:* against an experiment; what happens past the critical load.

## Species (`omphys-species`)

**Evidence: fair.** Theory and all the tests: [species transport](../theory/species-transport.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Diffusion, transport and reaction, 2D and 3D | Manufactured | orders 2.00 and 3.02, 1.94 and 2.94 | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/species/tests/integration/test_species_mms.py) |
| Diffusion into a thick medium | Exact | limit 10⁻³ (backward Euler), 5·10⁻⁵ (adaptive Crank–Nicolson) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/species/tests/integration/test_species_analytic.py) |
| Reaction of Michaelis–Menten in a slab, degree 2 | Exact (integrated on its own) | 3·10⁻⁹ | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/species/tests/integration/test_species_kinetics.py) |
| Hydrogen through a slab, three meshes | Exact (series) | 2.4 %, 1.2 %, 0.62 % of the steady flow from 10 s on, the error of the time step; a little more before, 2.5 % at 3 s | By hand: [permeation](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/hydrogen_permeation_reference/README.md) |
| Hydrogen through a slab with traps that fill, three meshes | Program (FESTIM) | 5.4·10⁻⁴, 1.4·10⁻⁴, 3.6·10⁻⁵ | By hand: [permeation](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/hydrogen_permeation_reference/README.md) |
| Two layers with different solubilities | Exact | limit 10⁻⁶ in the flux, for ratios from 10⁻⁴ to 10⁴ | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/species/tests/integration/test_species_partition.py) |

FESTIM and Omphys use the same library of finite elements, so their agreement says less than that with the series.

**Limits**

- *Refused or absent:* concentrated mixtures, ions moved by an electric field, porous media as such (give effective values), solubilities
  that are not proportional.
- *Weak:* where the flow is much faster than the diffusion, a sharp front needs fine cells; the stabilisation, on by default, avoids oscillations but not
  the need for the mesh. It is off by default when the velocity changes with time.
- *Not verified:* against an experiment.

## Your own equation (`omphys-pde`)

**Evidence: strong** for the terms of the module. Theory and all the tests: [pde](../theory/pde.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| All the coefficients, 2D, 3D and axisymmetric | Manufactured | limit: orders within 0.2 of the expected 2, 3 and 4 | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/pde/tests/integration/test_pde_mms.py) |
| Heat, species and currents written as an equation | The modules of this page | to round-off | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/pde/tests/integration/test_pde_equivalence.py) |
| Conductivity of four microstructures, contrasts up to 100 | Published (Keshav, Herb and Fritzen, 2025) | up to 0.31 % | By hand: [microstructures](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/microstructure_conductivity/README.md) |

**Limits**

- **The equation is yours.** Omphys cannot know whether it is the right one. `omphys verify` checks that it is solved as written:
  see [Verify your own equation](../how-to/verify-your-own-equation.md).
- *Refused or absent:* a vector unknown; time terms that couple two equations.
- *Weak:* there is no stabilisation. Where transport beats diffusion within a cell the solution oscillates, and the run says so.

## Flow (`omphys-flow`)

**Evidence: strong.** Theory and all the tests:
[laminar flow](../theory/laminar-flow.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Velocity, 2D and 3D, degree 2 | Manufactured | orders 3.00 and 2.96 | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/flow/tests/integration/test_flow_mms.py) |
| Heat and a species carried by a flow that is solved, 3D and axisymmetric | Manufactured | orders 1.89 and 2.94 (3D), 1.98 and 3.10 (axisymmetric) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/flow/tests/integration/test_flow_transport.py) |
| Cavity dragged by its lid, Re 100 and 400 | Published (Ghia, Ghia and Shin, 1982) | up to 0.93 % and 0.62 % of the speed of the lid; not from the mesh | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/flow/tests/integration/test_flow_cavity.py) |
| Cylinder in a channel, steady, Re 20, cells of 3 mm | Published (FeatFlow) | drag 0.001 %, lift equal in its four digits, pressure difference 0.15 % | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/flow/tests/integration/test_flow_cylinder.py) |
| Cylinder that sheds vortices, Re 100, degree 3, steps of 1.25 ms | Published (FeatFlow) | drag 0.005 %, lift 0.003 %, frequency 0.03 %; with steps of 10 ms the lift is 2.7 % low | By hand: [cylinder](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/cylinder_vortex_shedding/README.md) |
| Air heated on one side, square, Ra 10³ to 10⁶, heat flow | Published (de Vahl Davis, 1983) | up to 0.3 %; largest velocities, up to 0.63 %. The paper gives 0.1 to 1 % as its own error | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/flow/tests/integration/test_flow_coupled.py) |
| The same in a cube, Ra 10³ to 10⁵ | Published (Lo, Young and Murugesan, 2005) | +0.09 %, +0.02 %, +0.02 %; largest velocities, up to 1.4 % | By hand: [cube](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/heated_cube/README.md) |
| Cylinder across a square duct, 3D, Re 20, cells of 7 mm at the cylinder | Program (NGSolve) and published (Braack and Richter, 2006, second hand) | drag 0.003 %, velocities 0.08 %, pressure difference 0.9 %, lift 2.7 %. With 20 mm: 0.06 %, 4 %, 7 % and **the wrong sign of the lift** | By hand: [3D flows](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/flow_3d_open_reference/README.md); 20 mm: [test](https://github.com/janioanselmo/Omphys/blob/main/modules/flow/tests/integration/test_flow_3d_open_reference.py) |
| The cube again, Ra 10³, 10⁴ and 10⁵, finest mesh, heat flow | Program (NGSolve) | −0.012 %, −0.10 %, −0.14 %; largest velocities, up to 0.28 % | By hand: [3D flows](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/flow_3d_open_reference/README.md); a coarse mesh at Ra 10⁴: [test](https://github.com/janioanselmo/Omphys/blob/main/modules/flow/tests/integration/test_flow_3d_open_reference.py) |

At Ra 10³ the 0.09 % of the cube does not fall with the mesh: NGSolve gives the value of Omphys, so the difference is in the published one.

**Limits**

- *Refused or absent:* turbulence, gases that compress, free surfaces, moving walls that change the shape, swirl in axisymmetric models.
- **The program does not know that a flow is turbulent.** It may return a steady solution that does not exist in reality. Compute the
  Reynolds number first.
- *Weak:* a coarse mesh oscillates, or the run stops, at high Reynolds numbers; there is no stabilisation. A note tells of a
  velocity that is far off, [not of every one](../theory/laminar-flow.md#is-the-mesh-fine-enough). Curved walls that let the fluid slip need
  `mesh.geometric_order: 2`: with straight cells the velocity there was 4 to 12 % low.
- *Weak:* large 3D models. The default solver is direct: the cube with 82 392 unknowns took 1.5 GB and 6 minutes. The
  [iterative solver](model-studies.md#iterative-solver-of-a-flow) takes less memory (273 666 unknowns in 1.7 GB and 45 minutes), for low and
  moderate Reynolds and Rayleigh numbers.
- *Weak:* the pressure at one point of a wall and a small force beside a large one, such as this lift, need much finer cells than the drag.
- *Not verified:* against an experiment; unsteady flow past an obstacle in 3D.

## Tissue (`omphys-bio`)

**Evidence: weak.** The heat of tissues is solved right; how well the models describe a tissue is mostly not shown. Theory and all the tests:
[bioheat](../theory/bioheat.md), [electroporation](../theory/electroporation.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Tissue with perfusion, 2D, 3D and axisymmetric | Manufactured | orders 2.10 and 3.10 (2D), 2.09 and 2.95 (3D), 2.10 and 3.11 (axisymmetric) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/bio/tests/integration/test_bioheat_mms.py) |
| Tissue warmed or cooled by the blood, adaptive steps | Exact | with tolerances of 10⁻⁷ (backward Euler) and 10⁻⁹ (Crank–Nicolson): 2·10⁻³ K and 6·10⁻⁶ K; thermal damage 0.29 % and 0.002 % | [temperature](https://github.com/janioanselmo/Omphys/blob/main/modules/bio/tests/integration/test_bioheat_analytic.py), [damage](https://github.com/janioanselmo/Omphys/blob/main/modules/bio/tests/integration/test_bioheat_damage.py) |
| Perfused slab, degree 2 | Exact | 10⁻⁹ K | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/bio/tests/integration/test_bioheat_analytic.py) |
| Thermal damage in a ramp from 37 to 57 °C, steps of 60, 30 and 15 s | Exact | 16 %, 4.0 %, 1.0 % | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/bio/tests/integration/test_bioheat_damage.py) |
| Current between needles in banana, 200, 350 and 500 V | **Measured** (Andrade and others, 2023) | **−7 %, −21 %, −20 %**; the last two are outside the interval of the measurements | [example](https://github.com/janioanselmo/Omphys/blob/main/examples/bio/electroporation_needles/README.md) |
| Ablation of liver with a needle, 22 V, 120 s, degree 2, refined at the tip | Program (NGSolve) | impedance and power 7·10⁻⁶; highest temperature 0.002 K; lesion 2·10⁻⁴. On the coarsest of three meshes: 3·10⁻⁴, 0.010 K and 2·10⁻³ | By hand: [ablation](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/rf_ablation_reference/README.md) |
| The same as the example ships, degree 2, 1 mm and 0.2 mm on the tip, steps of 5 s | Program (NGSolve) | current 0.13 %, highest temperature −0.11 K, lesion about 0.5 %. With degree 1, no refinement and backward Euler, as it was up to 1.6: 3.6 %, −2.2 K and **+9.2 %** | [example](https://github.com/janioanselmo/Omphys/blob/main/examples/bio/rf_ablation/README.md) |

The cause of the 20 % was not found. No value was adjusted.

**Limits**

- **Not for decisions about a patient.** The lesion of one ablation agrees with another program; none was shown to agree with an experiment. With
  the data printed in a published study, both programs give larger lesions than that study computed and measured ([details](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/rf_ablation_reference/README.md#published-ablations)).
- *Absent:* water that boils (keep the tissue below 100 °C), pores that close after a pulse, the difference between the pulses of a train.
- *Weak:* the damage is very steep in the temperature, so its error is much larger than that of the temperature: halve the step.
- *Weak:* the damage constants hold in a limited range that their sources mostly do not state. Those of liver give a lesion after about an hour
  at 37 °C, so start the damage only where the tissue is heated.

## Chemistry (`omphys-chemistry`)

**Evidence: fair.** Preview: options may still change. Theory and all the tests: [reaction kinetics](../theory/reaction-kinetics.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Rates of reactions, point by point | Program (Cantera) | limit 10⁻¹²; up to 1.0·10⁻³ where they come from tables (falloff and P-log) | [rates](https://github.com/janioanselmo/Omphys/blob/main/modules/chemistry/tests/test_cantera_reader.py), [pressure](https://github.com/janioanselmo/Omphys/blob/main/modules/chemistry/tests/test_pressure_rates.py) |
| Hydrogen and oxygen in a closed box, 1500 K, 160 steps | Program (Cantera) | 3.9·10⁻⁵ (backward Euler), 3.3·10⁻⁶ (Crank–Nicolson) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/chemistry/tests/integration/test_closed_box.py) |
| Robertson's stiff reactions, up to 10¹¹ s | Published (test set for stiff problems) | 0.57 % in the two rare species with a tolerance of 10⁻⁴; 6.2 % with 10⁻² | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/chemistry/tests/integration/test_robertson.py) |
| Reversible reaction with its heat, 2D, 3D and axisymmetric | Manufactured | orders 1.99 and 2.95 (2D), 1.91 and 2.96 (3D), 1.99 and 3.01 (axisymmetric) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/chemistry/tests/integration/test_reaction_mms.py) |

**Limits**

- *Absent:* flames and combustion, concentrated mixtures, reactions on surfaces, electrochemistry.
- *Weak:* a mechanism does not say where it holds. One for gases at 1500 K used in water at 300 K runs without a warning.
- *Not verified:* against an experiment; reactions carried by a computed flow.

## Battery (`omphys-battery`)

**Evidence: fair.** The electrochemistry is that of [PyBaMM](https://pybamm.org). Preview: options may still change. Theory and all the
tests: [battery cells](../theory/battery-cells.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Cell without cooling, axisymmetric and 3D | Exact | limit 10⁻⁹ | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/battery/tests/integration/test_battery_exchange.py) |
| Cell at one temperature, 1200 s, windows of 30 s | Program (PyBaMM alone) | 0.10 K in 15.7 K, falling with the window | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/battery/tests/integration/test_battery_cell.py) |
| Warming of a real cell at the end of a discharge at C/2, 1C and 1.5C | **Measured** (Chen and others, 2020, three cells) | **9.5, 20.7 and 31.9 K; measured 6.8 to 8.8, 15.5 to 19.2 and 25.9 to 31.7 K** | By hand: [discharge](https://github.com/janioanselmo/Omphys/blob/main/modules/battery/benchmarks/lgm50_discharge/README.md) |

Over the first three quarters of the discharge the model is within the measured cells, or up to 0.5 K above the warmest. Then it is too warm, and it
ends 4 to 6 % too soon. No value was adjusted to the discharges.

**Limits**

- *Absent:* ageing, swelling, thermal runaway, current that varies along the electrodes, cells that share a current.
- *Weak:* the end of a discharge (above).
- *Not verified:* a pack of cells, a charge, other types of cell. **Not for safety decisions.**

## Couplings (`omphys-multiphysics`)

**Evidence: fair.** Theory and all the tests: [multiphysics](../theory/multiphysics.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Joule heating with a conductivity that follows the temperature, 2D | Manufactured | orders 1.99 and 3.11 | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/multiphysics/tests/integration/test_joule_mms.py) |
| Wire heated by its current, 3D | Exact | 0.17 %, that of the flat facets of its round side | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/multiphysics/tests/integration/test_joule_analytic.py) |
| Two electrodes in salt water, 3D, 20 s | Program (private) | power 0.01 %; warming 0.01 and 0.14 % at the end, up to 0.56 % before it | By hand: [electrodes](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/petri_electrodes_reference/README.md) |
| Thermal stress in a thick cylinder, radial displacement | Exact (Timoshenko and Goodier) | 1.3·10⁻⁶ | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/multiphysics/tests/integration/test_thermal_expansion.py) |
| Two steels joined in a hot pipe, properties that follow the temperature, cells of 0.5 mm | Program (NGSolve) | displacement 1.4·10⁻⁷, von Mises stress 0.04 % away from the joint. With 2 mm: 7·10⁻⁶ and 0.42 %. In 3D, a pad on a plate, 1.5 mm: 0.15 % and 1.5 % | By hand: [thermal stress](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/thermal_stress_reference/README.md) |
| Thermal expansion, plane strain | Manufactured | orders 1.96 and 3.09 | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/multiphysics/tests/integration/test_thermal_expansion.py) |

**Limits**

- *Refused or absent:* a solid that heats itself as it deforms; a flow and a solid that push each other.
- *Weak:* a strong coupling may not converge with the default strategy: the run stops. Try the monolithic
  strategy ([how to choose](../how-to/choose-a-coupling-strategy.md)); contacts are refused in it.
- *Not verified:* against an experiment.

## High frequency (`omphys-rf`)

**Evidence: strong for waveguides, fair for the rest.** In development, in no release yet. Theory and all the tests:
[electromagnetic waves](../theory/electromagnetic-waves.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Field in a cube, 3D | Manufactured | orders 1.05 and 2.17 (expected 1 and 2 for these elements) | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/rf/tests/integration/test_rf_mms.py) |
| Iris in a waveguide, 8.5 to 12 GHz, 0.2 mm at the edges | Program (NGSolve) and mode matching | 1.9·10⁻³ in the S-parameters; 8.4·10⁻³ with 0.8 mm | By hand: [iris](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/waveguide_iris_reference/README.md) |
| The same with a slot across the width, with losses | Program (NGSolve) and mode matching | 3.1·10⁻⁵; 1.5·10⁻³ without losses | By hand: [slot](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/waveguide_capacitive_iris_reference/README.md) |
| Ten lowest modes of a box, degree 2 | Exact | none missing; 2.8·10⁻⁴ in the square of the frequency | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/rf/tests/integration/test_cavity_modes.py) |
| Load heated in a waveguide | Exact | power 0.18 %, temperature 0.2 % | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/rf/tests/integration/test_rf_heating.py) |

**Limits**

- *Refused or absent:* antennas seen from far away, ports other than TE10 of a rectangular guide, periodic sides, materials with
  directions, 2D models.
- *Weak:* a mesh with few cells for each wavelength. With degree 2, 2.1 cells gave 12 % and 5 cells gave 1.6 %; the run says how many there are.
- *Weak:* models much smaller than the wavelength (under 10⁻⁴ of it): round-off grows, and at 10⁻⁶ the field is wrong. The run warns; use the electric module.
- *Not verified:* against an experiment; open space only with a current whose field is known.

## Co-simulation (`omphys-cosim`)

**Evidence: weak.** What the module does is right in its tests; the use it is made for was not tried. Preview: options may still change. How to:
[co-simulate with preCICE](../how-to/co-simulate-with-precice.md).

| Case | Compared with | Difference | Proof |
| --- | --- | --- | --- |
| Bar cut in two, each half in its own run, heat | One run of the whole bar | 5.4·10⁻¹⁴ of the warming when each window is repeated to convergence; 2.6 %, 1.3 % and 0.71 % when it is not, with windows of 2, 1 and 0.5 s | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/cosim/tests/integration/test_two_participants.py) |
| Wall of two materials, steady | Exact | equal in the six decimals printed, in K | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/cosim/tests/integration/test_cosim_examples.py) |
| Plate cooled in a tank, with a small program for the water | Exact | 0.031 K in 70 K; 0.39 K with backward Euler | [test](https://github.com/janioanselmo/Omphys/blob/main/modules/cosim/tests/integration/test_cosim_examples.py) |

**Limits**

- *Refused or absent:* more than one physics on the side of Omphys, axisymmetric models, contacts, the mixed form of solids, sweeps.
- *Not verified:* **with OpenFOAM, SU2 or any other fluid program.** Begin with a case whose answer you know.
- *Weak:* an exchange once per window has an error of its own, of first order in the window.

## Very small, very large, very weak, very strong

The same models were solved from 1 nm to 1 km and with loads from 10⁻¹² to 10¹² of the normal one, in other units of length,
mass, time, temperature, current and amount of substance: the answer must then be the same number. It is, within
10⁻⁶ of the largest value of each kind, and with the direct solver most often within 10⁻¹³
([test](https://github.com/janioanselmo/Omphys/blob/main/core/tests/integration/test_extreme_scales.py)).

| Physics | Cases |
| --- | --- |
| Heat | a source and convection, a conductivity that follows the temperature, radiation, a transient with events, periodic sides, the iterative solver |
| Electric | currents and electrostatics, with the forces |
| Solid | linear and neo-Hookean |
| Species, your own equation, tissue | a saturating reaction, a term in u², perfusion |
| Flow | a cavity whose lid moves, without inertia |
| Together | Joule heating (monolithic) and thermal expansion |

The mesh came from a file there. What does have a limit:

| What | Limit | What happens beyond it |
| --- | --- | --- |
| Shapes drawn in the model, 2D and 3D | Safe from about 10 µm; most shapes still work at 1 µm. The CAD kernel takes points 0.1 µm apart as one | The run stops and says so. For smaller parts, mesh the geometry elsewhere in a larger unit and give the [file with its unit](model-geometry.md): nanometres work. Intervals, in 1D, have no such limit |
| Spheres | 300 km works, 1000 km does not | The run stops: Gmsh makes no cells. Use a file here too |
| A small change over a large value | About 10⁻¹² of the large value. In a part at 300 K that warms by 10⁻¹⁰ K, the warming was off by 0.8 % and the heat flow by 4 %; with 10⁻⁷ K, by 10⁻⁵ and 5·10⁻⁵ | **Nothing tells you**: it is round-off. Count the temperature from the one around the part, when no property and no radiation depend on it |
| Hyperelastic solids with tiny strains | Strains of 5·10⁻⁹ work, 5·10⁻¹⁰ do not | The run stops: Newton's method does not converge. Use `linear_elastic`, which has no such limit |
| Transient flow with inertia, density times velocity below 10⁻⁹ kg/(m²·s) | At 3·10⁻⁹ the force was right to 10⁻⁹; at 3·10⁻¹² it was off by 10⁻⁴ | **Nothing tells you**: the inertia is neglected. Use `inertia: false`, which has no such limit, when the Reynolds number allows it |

## Two things that hold for every module

- **Periodic sides whose meshes do not match** lose accuracy with elements of degree 2: an order of about 1.5 instead of 3, where a flux crosses
  them ([periodic constraints](model-physics.md#periodic-conditions)). Mesh the two sides alike.
- **Results of older versions.** Errors that changed results were found and corrected; each is under *Fixed* in the
  [changelog](https://github.com/janioanselmo/Omphys/blob/main/CHANGELOG.md). The latest are of 1.5.0: radiation between surfaces with an obstacle in the way (0.1.0 to 1.4.0), and the pressure of a held
  incompressible solid (1.3.0 to 1.4.0). Use the latest version, and run old models again.

Found a result that does not agree with yours? [Tell us](https://github.com/janioanselmo/Omphys/issues): a case that fails is worth more here than one that passes.
