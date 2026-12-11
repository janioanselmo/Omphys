# ADR 0039: Module physics in the FreeCAD add-on: an *Omphys physics* object and an `ExtraYaml` escape hatch

- **Status:** Accepted (pre-approval, Jânio, 2026-12-09: "até chegar a primeira versão,
  fica TUDO pré-aprovado!"; the ticket's recommendation is followed)
- **Date:** 2026-12-11
- **Ticket:** `FREECAD_BIO_PDE` (author's decision, 2026-12-11: focus on Omphys's
  differentiators)

## Context

The FreeCAD add-on (ADR 0021) makes Omphys a solver of the FEM workbench. It
translates FEM's own objects (materials, thermal, mechanical and electric
constraints) into a model file, so it reaches heat transfer, solid mechanics,
electric currents and their couplings: what FreeCAD's Elmer already offers.
What Omphys has that FreeCAD's solvers lack, Pennes bioheat with Arrhenius
damage (`omphys-bio`, ADR 0032) and a PDE written by the user in coefficient or
general form with units (`omphys-pde`, ADR 0026), has no FEM object to come
from: no constraint holds a blood perfusion rate or a diffusion coefficient.

Two constraints shape the answer. The add-on never imports Omphys (FreeCAD's
Python is older; the model file is the contract, ADR 0021), so it cannot ask
the schema at run time. And what a module declares grows: a physics option or
parameter added to `bioheat` should reach FreeCAD without hand-written GUI code.
The complete model schema (`api.model_schema(modules=True)`, ADR 0036) already
lists, per physics type, its parameters, options, sources and the material
properties it reads, with units.

## Decision

1. **An *Omphys physics* analysis object** (`Fem::OmphysPhysics`, a
   `Fem::ConstraintPython` whose `Proxy.Type` names it), one per module physics,
   with a `PhysicsType` (`bioheat` or `pde`) and `References` (solids; empty:
   every material). Its properties are **generated from what the module
   declares**: `scripts/freecad_catalog.py` reads the complete schema (and, for
   `pde`, whose `equation` block the schema leaves open, the module's
   coefficient tables) and writes `omphys_freecad/physics_catalog.json`, shipped
   with the add-on; a test regenerates it and fails when it is out of date. Each
   setting is one FreeCAD property (`BloodDensity`) and one model key
   (`blood_density`) placed by its kind: physics `parameters`, `options`,
   material properties of every material (a material card key of the same name
   overrides), a source, or the `pde` `equation` and coefficients. Values are
   text: a number with its unit, a list for vectors, an expression otherwise
   (units in brackets).
   - **`bioheat`** upgrades the heat transfer of the analysis: every FEM thermal
     constraint (temperature, heat flux, convection, radiation, body heat source,
     initial temperature) applies to it, and the couplings (`joule_heating`,
     `thermal_expansion`) take it as their heat physics. The manifest's lesion
     volume (`region_quantities`) is shown in the run summary.
   - **`pde`**: one physics per object, its conditions from a second object,
     the *Omphys boundary condition* (`Fem::OmphysBoundary`: faces, `Kind`
     `dirichlet` or `flux`, `Value`, `Absorption`, a link to its physics). A
     `pde` alone needs no FEM material.
2. **`ExtraYaml` on the solver** (a string list): YAML laid over the translated
   model (mappings merge key by key, other values replace, `null` removes), for
   what no object says yet (probes, library materials, a second study...). The
   merged model is checked by the engine in *Prepare* (`omphys validate`, the
   checks of `api.validate_text`, ADR 0036) before any run. The add-on reads it
   with FreeCAD's PyYAML when present, JSON otherwise; the import-linter contract
   of ADR 0021 allows that one optional import.
3. **Check asks the engine.** When the model uses a module physics, *Check*
   runs `omphys modules` and fails with a clear message if the engine lacks it.
   `omphys-bio` joins the engine with the release after 0.1.0, so bioheat
   through FreeCAD needs that release or later.

The object came first and covers `bioheat` and `pde`; `ExtraYaml` is the hatch
for the rest, as the ticket recommended.

## Alternatives considered

- **`ExtraYaml` only**: no GUI for the differentiators; the user writes YAML
  inside FreeCAD and gets errors only at *Prepare*. Kept as the hatch, not as
  the way.
- **Hand-written properties per physics**: drifts from the modules; every new
  parameter needs add-on code. The generated catalog follows them.
- **Reuse FEM constraints** (a body heat source for metabolism, a temperature
  for a PDE's Dirichlet value): wrong units and meaning, and nothing for
  perfusion, damage or PDE coefficients.
- **Elmer's `Equation` objects**: they configure Elmer's solver sections, not
  physics data; Omphys does not read them (the how-to says so).
- **Import Omphys in FreeCAD to read the schema live**: breaks ADR 0021 (FreeCAD's
  Python is older than Omphys's).

## Consequences

- FreeCAD users reach Pennes bioheat (perfusion, metabolism, Arrhenius damage,
  SAR, lesion volume) and user-written PDEs with units, which no FreeCAD solver
  offers, verified through the add-on's own translate and run path against
  closed forms (`tests/test_analytic_cases.py`, `tests/freecad_smoke.py`).
- A module that changes what it declares changes the catalog: regenerate it
  (`uv run python scripts/freecad_catalog.py`); the test says when. New module
  physics are added to the generator's list.
- Per-material tissue values that differ go in the material card (by key) or in
  `ExtraYaml`; a library material (`library: bio/muscle`) only through
  `ExtraYaml` for now.
- Amends ADR 0021 (its mapping table gains the Omphys objects and the solver's
  `ExtraYaml`); related: ADR 0026 (pde), 0032 (bio), 0036 (schema, validation).
