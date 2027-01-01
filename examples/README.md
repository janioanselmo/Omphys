# Examples

Ready-to-run models grouped by field (`thermal/`, `electrical/`, `mechanical/`,
`biomedical/`, ...). Each example is a folder with the YAML model, its geometry
and a short README explaining what it shows.
| Example | What it shows |
| --- | --- |
| [`thermal/steel_wall`](thermal/steel_wall/README.md) | Steady conduction with fixed temperature and convection, against the 1D analytical solution. |
| [`thermal/insulated_wall`](thermal/insulated_wall/README.md) | The same brick wall bare and with 10 cm of mineral wool, in one model: 65.98 and 7.135 W/m² against resistances in series. |
| [`thermal/hot_water_pipe`](thermal/hot_water_pipe/README.md) | A copper pipe with hot water, bare and insulated: 27.34 and 8.814 W per metre against the closed form. |
| [`thermal/heat_sink`](thermal/heat_sink/README.md) | An aluminium heat sink with seven fins under 20 W: 58.7 °C at the chip, against the formula of an array of fins (58.5 °C). |
| [`thermal/copper_trace`](thermal/copper_trace/README.md) | A copper trace that heats a circuit board with its 4 A: 21.5 K above the air, against a cosine series. |
| [`thermal/processor_board`](thermal/processor_board/README.md) | A circuit board with a 90 W processor under a heat sink of 15 fins, and the parts around it: 68 °C at the processor, the heat sink against the sum by hand. |
| [`thermal/boiled_egg`](thermal/boiled_egg/README.md) | An egg from the fridge in boiling water: 13 minutes until the middle sets, against the exact solution of a ball. |
| [`thermal/cup_of_coffee`](thermal/cup_of_coffee/README.md) | A cup of coffee that cools on the table: 23 minutes to 60 °C, next to the sum with one temperature for all of it. |
| [`thermal/heated_floor`](thermal/heated_floor/README.md) | A tiled floor heated by pipes of warm water: 91 W/m² and a floor even within 0.8 °C, against the formula of a row of pipes. |
| [`thermal/pipe_insulation`](thermal/pipe_insulation/README.md) | Axisymmetric (r, z) model of a pipe's insulation with convection, against the radial analytical solution. |
| [`thermal/hollow_sphere`](thermal/hollow_sphere/README.md) | Hollow sphere built from two Gmsh spheres by a boolean difference (ADR 0046), boundaries named by the sphere they lie on, against the radial solution. |
| [`thermal/reentrant_corner`](thermal/reentrant_corner/README.md) | L-shaped plate with an unbounded gradient at the inner corner, the mesh refined there (`mesh.refinements`), against the exact singular solution. |
| [`thermal/oscillating_wall`](thermal/oscillating_wall/README.md) | Steel block under a wall whose temperature oscillates: one mesh refined for a whole transient step (`mesh.adaptive`), against the exact periodic solution. |
| [`thermal/layered_plate`](thermal/layered_plate/README.md) | Two-layer plate from a STEP file: regions from CAD solid names, boundaries by plane, against the analytical solution. |
| [`thermal/copper_slab`](thermal/copper_slab/model.yaml) | Transient conduction with fixed temperature and convection, written every minute for 10 minutes; copper reaches steady state within the first step (the tutorial shows how to watch the warm-up). |
| [`thermal/radiant_oven`](thermal/radiant_oven/README.md) | Surface-to-surface radiation: a heater radiating to a load in a closed cavity, one patch per facet; the net radiation balances the heater's power. |
| [`thermal/wall_sweep`](thermal/wall_sweep/README.md) | A parametric sweep (`omphys sweep`): the steel wall for 3 conductivities x 4 thicknesses, the thickness driving geometry, mesh and probe; `sweep.csv` against the closed form at all 12 points. |
| [`thermal/fin_sweep`](thermal/fin_sweep/README.md) | A sweep of the heat transfer coefficient on an aluminium fin (5 points): tip temperature and heat flow through the base against the fin formula with a convective tip. |
| [`thermal/circuit_board`](thermal/circuit_board/README.md) | A 2 W component on a printed circuit board that conducts 67 times better in its plane than through it (`principal` conductivity, ADR 0048): temperatures against a double cosine series. |
| [`thermal/angle_ply_laminate`](thermal/angle_ply_laminate/README.md) | A ±45° carbon/epoxy laminate, one material in two orientations: effective conductivity and free-edge temperatures against the closed form. |
| [`electric/busbar`](electric/busbar/README.md) | Stationary electric currents in a copper busbar with 10 mV between its ends: the boundary `current` against Ohm's law (R = L/(σA)). |
| [`electric/busbar_joint`](electric/busbar_joint/README.md) | Two copper bars from a STEP file joined with an electrical contact resistance: the potential jumps at the joint; current and `contact_power` against resistances in series. |
| [`electric/capacitor_fringing`](electric/capacitor_fringing/README.md) | Electrostatics of two metal discs in air (axisymmetric): the fringing field adds 41 % to the parallel-plate capacitance; capacitance matrix and the force between the discs. |
| [`solid/bracket_with_hole`](solid/bracket_with_hole/README.md) | A steel bracket pulled beside its hole: the stress is 3.36 times that of the plain bar, against 3.35 by Heywood's fit. |
| [`solid/cantilever`](solid/cantilever/README.md) | Linear elastic steel cantilever in plane stress (P2): tip deflection against Euler-Bernoulli, reaction force at the clamp, von Mises stress. |
| [`solid/cantilever_modes`](solid/cantilever_modes/README.md) | Natural frequencies of a 3D steel cantilever (P2, `eigenfrequency` step): the first bending pairs against Euler-Bernoulli, mode shapes as an XDMF series indexed by mode number. |
| [`solid/tuning_fork`](solid/tuning_fork/README.md) | A steel tuning fork, from shapes: its note, 441 Hz, and the modes of its stem, against a bar held at the bottom of the bow. |
| [`solid/glockenspiel_bar`](solid/glockenspiel_bar/README.md) | A steel bar with nothing holding it, the A of 880 Hz: six modes of zero frequency, then the note, against Euler-Bernoulli. |
| [`solid/connecting_rod`](solid/connecting_rod/README.md) | A connecting rod pulled with 20 kN: how much it stretches, and the stress of its shank against F/A. |
| [`flow/lid_driven_cavity`](flow/lid_driven_cavity/README.md) | Laminar flow in a square cavity whose lid slides (Navier-Stokes, Re = 100, and 400 with a parameter): the velocity on the centre lines against Ghia, Ghia and Shin (1982). |
| [`flow/heated_pipe`](flow/heated_pipe/README.md) | Water heated in a pipe by a uniform wall flux (axisymmetric): the velocity is solved, then carries the heat; flow rate and developed temperature profile against theory, and energy balance. |
| [`flow/copper_coil`](flow/copper_coil/README.md) | Cold water in a small copper coil kept hot outside (3D, half by symmetry): it leaves at 37.0 °C, where a straight tube of the same length would give 33.2 °C. |
| [`flow/vortex_street`](flow/vortex_street/README.md) | Flow past a round post at Reynolds number 100: vortices leave it one side after the other; their rhythm and the drag against a published benchmark. |
| [`flow/heated_cavity`](flow/heated_cavity/README.md) | Natural convection of air in a square cavity heated from one side: the flow reads the temperature (Boussinesq) and carries it, one coupled group; velocities and Nusselt number against de Vahl Davis (1983). |
| [`flow/thermosolutal_cavity`](flow/thermosolutal_cavity/README.md) | The same cavity with moist air: the flow reads the temperature and the concentration of the vapour, two buoyancies in one coupled group of three physics; the same benchmark at the sum of the two Rayleigh numbers. |
| [`species/reactive_channel`](species/reactive_channel/README.md) | Steady transport along a channel with plug flow, dispersion and first-order decay, SUPG on (the default): outlet concentration and molar flows against the closed form. |
| [`species/consecutive_reactions`](species/consecutive_reactions/README.md) | Two species in a catalyst slab, A → B → products, each a `species_transport` with its own `field` name; both profiles and the molar flows against the closed form. |
| [`species/sorption_in_a_slab`](species/sorption_in_a_slab/README.md) | A species soaks into a slab whose sites hold it (`immobile_exchange`), then the equilibrium: the uptake against diffusion with an effective diffusivity, the final amounts against the isotherm. |
| [`pde/boundary_layer`](pde/boundary_layer/README.md) | A convection-diffusion-reaction equation written in coefficient form (`pde` physics): the outlet boundary layer and the boundary flows against the closed form. |
| [`pde/manufactured`](pde/manufactured/model.yaml) | Every coefficient of the coefficient form, one a function of the gradient (`diff`), checked by `omphys verify` with a manufactured solution: L2 and H1 rates 3.26 and 2.13 with P2. |
| [`multiphysics/exothermic_slab`](multiphysics/exothermic_slab/README.md) | A reversible exothermic reaction in a porous slab, read from a mechanism file, as sources and with the coupling `reactions`: concentrations, temperature and flows against an independent solution. |
| [`multiphysics/joule_wire`](multiphysics/joule_wire/README.md) | Copper wire heated by its own current: electric currents and heat transfer coupled by `joule_heating`, with the conductivity tabulated in the temperature (one coupled group, segregated fixed point); Joule power against U I. |
| [`multiphysics/thermal_stress_bar`](multiphysics/thermal_stress_bar/README.md) | A steel bar heated by 100 K between two rigid walls: heat and solid coupled by `thermal_expansion`, σ = −EαΔT = −240 MPa and the push on the walls. |
| [`multiphysics/thermal_stress_pipe`](multiphysics/thermal_stress_pipe/README.md) | A thick steel pipe, hot inside: axisymmetric thermal stress against Timoshenko and Goodier's closed form. |
| [`multiphysics/battery_discharge`](multiphysics/battery_discharge/README.md) | A cylindrical lithium-ion cell (21700, axisymmetric) discharged at 1C to its voltage limit, its electrochemistry solved with the temperature (`battery_cell`, module `omphys-battery`, needs PyBaMM): surface temperature and end of the discharge next to measurements of three cells. |
| [`rf/waveguide_window`](rf/waveguide_window/README.md) | A PTFE plug across a WR-90 waveguide (`electromagnetic_waves`, module `omphys-rf`, in the repository only for now), 8 to 12 GHz: S11 and S21 against the transmission line, and the frequency at which nothing comes back. |
| [`bio/muscle_slab`](bio/muscle_slab/README.md) | Pennes bioheat (`bioheat`, module `omphys-bio`): a muscle layer from the tissue library, perfused by blood at 37 °C and cooled by air; temperatures and surface heat flow against the closed form. |
| [`bio/rf_ablation`](bio/rf_ablation/README.md) | Radiofrequency ablation of liver around a needle electrode (axisymmetric, from a STEP file): Joule heating with σ(T), Pennes bioheat, Arrhenius damage and perfusion that dies with it; current and Joule power against U I, lesion volume. |
| [`bio/electroporation_needles`](bio/electroporation_needles/README.md) | Electroporation of a banana disc between two needles (3D, a quarter): a conductivity that rises with the highest field each point has had (`electroporation_sigmoid`, module `omphys-bio`), volumes above two thresholds, and the currents at 200, 350 and 500 V next to measured ones. |
| [`bio/electroporation_tumor`](bio/electroporation_tumor/README.md) | Electroporation of a tumor under the skin between two plates (3D, four tissues whose conductivities rise with the field): the part of the tumor above two thresholds from 50 to 700 V, next to a published curve. |
| [`cosim/two_slabs`](cosim/two_slabs/README.md) | Two `omphys run` coupled by preCICE (`co_simulation`, module `omphys-cosim`): the steel and the aluminium halves of a wall, against thermal resistances in series. |
| [`cosim/stirred_tank`](cosim/stirred_tank/README.md) | A steel plate quenched in a tank of water that another program computes (`tank.py`, about 70 lines of Python with preCICE), against the exact series. |

```bash
uv run omphys validate examples/thermal/copper_slab/model.yaml
omphys run examples/electric/busbar/model.yaml        # electric currents: 298 A for 10 mV
omphys run examples/electric/busbar_joint/model.yaml  # contact resistance: 186.7 A, 0.697 W in the joint
omphys run examples/electric/capacitor_fringing/model.yaml  # electrostatics: 0.978 pF, 3.79 uN between the discs
omphys run examples/thermal/circuit_board/model.yaml  # anisotropic board: 66.6 degC at the component
omphys run examples/thermal/angle_ply_laminate/model.yaml  # +-45 degree laminate: k_eff = 1.956 W/(m*K)
omphys run examples/solid/cantilever/model.yaml       # linear elasticity: 0.160 mm at the tip
omphys run examples/solid/cantilever_modes/model.yaml # natural frequencies: 40.8 Hz (twice)
omphys run examples/species/reactive_channel/model.yaml  # species: c = 0.3686 mol/m^3 at the outlet
omphys run examples/pde/boundary_layer/model.yaml     # generic PDE: u = 0.6095 mol/m^3 at x = 0.5 m
omphys verify examples/pde/manufactured/model.yaml    # your equation's convergence rates (MMS)
omphys run examples/multiphysics/joule_wire/model.yaml  # Joule heating: 307.1 K, 17.75 A
omphys run examples/multiphysics/thermal_stress_bar/model.yaml  # thermal stress: 240 MPa between two walls
omphys run examples/multiphysics/battery_discharge/model.yaml  # battery cell: 47.3 degC at the surface, 2.5 V at 3371 s
omphys sweep examples/rf/waveguide_window/model.yaml  # waveguide: S11 = 0.0035 at 9.75 GHz, 0.475 at 8 GHz
omphys run examples/bio/rf_ablation/model.yaml        # RF ablation: 89.3 degC, lesion 0.676 cm^3
omphys run examples/bio/electroporation_needles/model.yaml  # electroporation: 0.794 A at 500 V (2 x the model's)
omphys run examples/bio/electroporation_tumor/model.yaml  # electroporation: 98 % of the tumor opened at 300 V
omphys run examples/thermal/steel_wall/model.yaml   # needs the FEM engine (conda, Docker or WSL2)
omphys run examples/thermal/copper_slab/model.yaml  # transient: an XDMF time series
omphys run examples/thermal/layered_plate/model.yaml  # geometry from a STEP file
omphys sweep examples/thermal/wall_sweep/model.yaml  # 12 runs, one table: results/wall_sweep/sweep.csv
omphys sweep examples/thermal/fin_sweep/model.yaml   # 5 values of h: results/fin_sweep/sweep.csv
omphys run examples/thermal/pipe_insulation/model.yaml  # 2d_axisymmetric
```

`omphys run` writes the fields (XDMF, open in ParaView) and `manifest.json` to
`results/<model name>/` next to the model file, or to the folder given with `-o`.
