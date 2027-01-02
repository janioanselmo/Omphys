# Glossary

The terms the documentation uses, with their meaning in Omphys. Code, names and
docstrings are in English; the last column gives the Portuguese term used in
the project's notes (the ubiquitous language of the domain). Keys of the model
file are written as `code`; the [model file reference](../reference/model-file.md)
lists every one.

## The model

| Term | Meaning | Portuguese |
| --- | --- | --- |
| Model file | The YAML file that describes a problem: geometry, mesh, materials, physics, couplings, studies, probes, output. Checked by `omphys validate`, solved by `omphys run`. | Arquivo do modelo |
| `schema_version` | Version of the model file format; `1` from release 0.1.0 to the last 1.x, `2` since 2.0. | Versão do esquema |
| Label | The name you give an entry of the model (a material, a physics, a coupling, a study, a probe), e.g. `heat` in `physics: {heat: {type: heat_transfer}}`. It names results files and links entries. | Rótulo |
| `type` | Which physics, coupling, condition, source or step an entry is (`heat_transfer`, `convection`, `transient`...). Physics and coupling types come from modules. | Tipo |
| Space | The dimension of the model: `1d`, `2d` (plane), `3d` or `2d_axisymmetric` (a body of revolution drawn in the (r, z) plane). | Espaço |
| Region (`Region`) | A volume subdomain (an area in 2D), with one material. | Região / domínio |
| Boundary (`Boundary`) | A named surface (a curve in 2D) where boundary conditions are applied and boundary quantities are reported. A side with no name and no condition takes the physics' natural condition (insulated, free, zero flux). | Contorno |
| Interface | A boundary between two regions, where interface conditions apply (contact resistance, a surface source, a fixed value). | Interface |
| Geometry source (`GeometrySource`) | Where the geometry comes from: a Gmsh primitive (`box`, `rectangle`...), a CAD file (STEP, IGES, BREP), an STL file, a Gmsh mesh file, or FreeCAD. | Fonte de geometria |
| `sides` | For a primitive, which sides (`xmin`, `xmax`, ...) form each named boundary. | Lados |
| Mesh, `max_size` | The cells (triangles, tetrahedra...) the geometry is divided into by Gmsh; `max_size` is the largest cell size. A `level` (coarse to very fine) chooses the sizes from the geometry. | Malha, tamanho máximo, nível |
| Material | The properties assigned to some regions (`thermal_conductivity`, `youngs_modulus`...), each with a unit and, optionally, a reference; written in the model or taken from a `library`. | Material |
| Property model (`PropertyModel`) | How a property is given: a constant, a table in a field (linear interpolation) or an expression. | Modelo de propriedade |
| `valid_for` | The range of a field over which a property is valid; the run warns when the solution leaves it. | Faixa de validade |
| Expression | A formula with units in brackets, such as `"20[kW/m^2] * cos(pi * x / 10[cm])"`, in coordinates, time `t` and solved fields; parsed, never evaluated as Python. | Expressão |
| Table | Values given at points of a variable (space, time or a field), interpolated linearly between them. | Tabela |
| Quantity (`Quantity`) | A value with its unit (pint), converted to SI at the boundary of the domain. A bare number is refused where a unit is expected. | Grandeza |

## Physics and couplings

| Term | Meaning | Portuguese |
| --- | --- | --- |
| Physics (`PhysicsInterface`) | One field equation with its conditions and sources, published by a physics module (`heat_transfer`, `electric_currents`, `solid_mechanics`, `species_transport`, `pde`; `bioheat` from the application module `omphys-bio`). | Física / interface física |
| Field (`FieldVariable`) | The unknown of a physics, with its unit: `temperature` (K), `electric_potential` (V), `displacement` (m, a vector), `concentration` (mol/m³), or the field you name in a `pde`. Its time order is 1 (heat) or 2 (displacement). | Campo / variável de campo |
| Boundary condition (`BoundaryCondition`) | What holds on a boundary: a fixed value (Dirichlet: `temperature`, `fixed`, `dirichlet`), a flux (Neumann: `heat_flux`, `traction`, `flux`) or a flux depending on the field (Robin: `convection`, `mass_transfer`). | Condição de contorno |
| Source (`Source`) | A term inside the regions: `heat_source`, `body_force`, `gravity`, `reaction`, `advection`... | Fonte |
| Initial value | The field at the start of a transient step (`initial`), constant or in space; for dynamic solids also the velocity. | Valor inicial |
| Discretization, P1, P2, P3 | The finite elements: continuous Lagrange polynomials of degree 1, 2 or 3 on each cell (`discretization: {degree: 2}`). | Discretização |
| Locking | Linear triangles and tetrahedra are too stiff in bending; quadratic (P2) elements avoid it. | Travamento |
| Plane strain, plane stress | The two plane 2D models of solids: a long body (`solid_mechanics` in `2d`) or a thin plate (`solid_mechanics_plane_stress`); both per metre of depth. | Deformação plana, tensão plana |
| Axisymmetric | A body of revolution solved in its (r, z) section; integrals carry 2πr, so flows and forces are over the whole body. | Axissimétrico |
| Coefficient form | The general equation the `pde` physics solves, $d_a \partial_t u + \nabla\cdot(-c\nabla u - \alpha u + \gamma) + \beta\cdot\nabla u + a u = f$, with the coefficients you give. | Forma de coeficientes |
| Coupling | A term that links two physics, published by a coupling module: `joule_heating` (current heats a conductor), `thermal_expansion` (temperature strains a solid). Its **roles** (`electric`, `heat`, `solid`) are bound to physics labels. | Acoplamento |
| Coupled group | Physics that read each other's fields (through a coupling or a property tabulated in another field), solved together. Physics that only read in one direction are solved in sequence instead. | Grupo acoplado |
| Solve plan | Which physics each step solves, in what order, and which form coupled groups; `omphys validate` prints it for coupled models. | Plano de solução |
| Segregated | The default strategy for a coupled group: each physics in turn, the others held, until all stop changing (a fixed point); `relaxation` and `acceleration` (`aitken`, `anderson`) speed it up. | Segregado |
| Monolithic | The strategy that solves all fields of a coupled group with one Newton's method (`coupling_strategy: monolithic`). | Monolítico |
| Quasi-static | A field solved without its time derivative at each instant of a transient step (electric currents; solids with `dynamics: quasi_static`). | Quase-estático |
| SUPG | Streamline-upwind Petrov–Galerkin, the stabilisation of convection-dominated transport (on by default in `species_transport`). | SUPG |
| Péclet number | Convection over diffusion, $\beta L / D$; the cell Péclet number $\beta h / (2D)$ above 1 makes plain Galerkin wiggle. | Número de Péclet |
| Surface-to-surface radiation | Radiation exchanged between surfaces across an unmeshed cavity (an **enclosure** of **patches**), with **view factors** and **radiosity**. | Radiação superfície-superfície |

## Studies and solvers

| Term | Meaning | Portuguese |
| --- | --- | --- |
| Study (`Study`) | A named sequence of steps; it prefixes the result files. Each step starts from the fields of the previous ones. | Estudo |
| Step | One stage of a study: `stationary`, `transient`, `eigenfrequency` or `eigenvalue`. | Etapa |
| Stationary | A step without time: the steady state or the static equilibrium. | Estacionário |
| Transient, `span` | A step that marches in time from `start` to `end` with a `step`; `output_every` sets how often fields are written. | Transiente |
| Adaptive time step | Steps that grow and shrink with an error estimate (`adaptive: {tolerance: ...}`), outputs still at `span.step`. | Passo de tempo adaptativo |
| θ scheme | Backward Euler (first order, the default) or Crank–Nicolson (second order) for fields with a first time derivative. | Esquema θ |
| Generalized-α | The time scheme for fields with a second time derivative (dynamic solids); its `spectral_radius` ρ∞ (default 0.8) damps the highest frequencies, 1 keeps them. | Alfa generalizado |
| Rayleigh damping | Damping proportional to mass and stiffness, $\mathbf{C} = a_M \mathbf{M} + b_K \mathbf{K}$, set by coefficients or by two (frequency, ratio) pairs. | Amortecimento de Rayleigh |
| Eigenfrequency step | Solves $\mathbf{K}\phi = \omega^2 \mathbf{M}\phi$: natural frequencies (Hz) and mode shapes of a solid. | Etapa de frequências naturais |
| Eigenvalue step | Solves the decay rates (1/s) and modes of a first-order field, such as temperature. | Etapa de autovalores |
| Mode, normalization | An eigenvector; its scale is arbitrary, fixed by `normalization: mass` ($\phi^T \mathbf{M} \phi = 1$, the default) or `max` (largest value 1). | Modo, normalização |
| Participation factor, effective modal mass | $\Gamma_d = \phi^T \mathbf{M} \mathbf{r}_d$ of a mass-normalised mode and the unit translation along $d$, and its square: the part of the mass that the mode moves along $d$. | Fator de participação, massa modal efetiva |
| Newton's method | How nonlinear problems are solved (PETSc SNES with line search); if it fails, pseudo-transient continuation is tried. | Método de Newton |
| Direct solver (MUMPS) | The default linear solver, a parallel LU factorisation; `solver: {linear_solver: iterative}` on a step chooses CG with GAMG instead. | Solver direto |
| FEM engine | FEniCSx (dolfinx, UFL, basix, PETSc, SLEPc), MPI and Gmsh: what `omphys run` needs, from conda-forge, the Docker image or, on Windows, WSL2. | Motor de elementos finitos |
| MPI | The message-passing library that runs a model on several processes (`mpirun -n 4 omphys run ...`). | MPI |

## Results

| Term | Meaning | Portuguese |
| --- | --- | --- |
| Run | One execution of `omphys run`, with its results folder and manifest. | Execução |
| Manifest (`manifest.json`) | The record of a run: versions and commits of the packages used, platform, the model's SHA-256, mesh, unknowns, timings, field ranges, boundary quantities, notes, warnings and files written. | Manifesto da execução |
| Boundary quantity | A value integrated over a named boundary: `heat_flow` (W), `current` (A), `molar_flow` (mol/s), `reaction_force_<axis>` (N), `flow` (`pde`). Positive leaving the domain (reactions: the force on the body). | Grandeza de contorno |
| Consistent (reaction) flow | A boundary quantity computed from the residual of the weak form, not from the gradient of the field; the balance over all boundaries closes to round-off. | Fluxo consistente (reação) |
| Derived quantity (`DerivedQuantity`) | A quantity computed from the fields: `von_mises_stress`, `joule_power`, energies. | Grandeza derivada |
| Probe | A point or a line of points where every field is sampled at each output instant, written to `<study>_<physics>_probes.csv`. | Sonda |
| XDMF, `.bp`, `.pvd` | Result formats: XDMF with HDF5 data (default; open with ParaView's *Xdmf3 Reader S*), ADIOS2 `.bp` folders keeping high-order fields at full order, VTK `.pvd` for FreeCAD. | Formatos de resultado |

## Verification

| Term | Meaning | Portuguese |
| --- | --- | --- |
| Verification | Evidence that the equations are solved right: convergence rates against manufactured solutions and agreement with closed forms. Every physics has both. | Verificação |
| Validation | Evidence that the model describes reality: comparison with experiments or with an independent reference solution (benchmarks; the repository publishes only relative differences). | Validação |
| Manufactured solution (MMS) | A chosen smooth function made exact by building the matching sources and boundary data; the error must then fall at the elements' rate. `omphys verify` does this for a `pde`. | Solução manufaturada |
| Convergence rate | The slope of the error against the cell size on refined meshes: for P*p* elements, *p* + 1 in the L2 norm and *p* in the H1 norm. | Taxa de convergência |
| Analytical (closed-form) solution | An exact formula for a simple case, used to check a run (the tutorials' hand calculations). | Solução analítica |

## Modules and installation

| Term | Meaning | Portuguese |
| --- | --- | --- |
| Core | The package `omphys`: geometry, mesh, materials, studies, solver driver, results, CLI. It knows no physics. | Núcleo |
| Module | A package `omphys-<name>` that adds physics (`PHYSICS`), couplings (`COUPLING`) or the content of a field (`APPLICATION`); listed by `omphys modules`. | Módulo |
| Module manifest (`ModuleManifest`) | What a module publishes about itself: kind, version, core compatibility, dependencies, physics and couplings. | Manifesto do módulo |
| Entry point | The Python packaging hook (group `omphys.modules` and others) through which the core finds installed modules. | Ponto de entrada |
| Windows installer | `Install-Omphys.ps1`, which installs the WSL distribution `Omphys-<version>` with the engine and writes the **engine file** that the interface and the FreeCAD add-on read. | Instalador para Windows |
| ADR | Architecture Decision Record, the numbered decisions in `docs/adr/`. | Registro de decisão de arquitetura |
