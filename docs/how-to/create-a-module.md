# Create a module

A module is a separate Python package that registers itself with the core
through an entry point (ADR 0008). `modules/heat/` is the reference.

## 1. Choose the kind

| Kind | Provides | May depend on |
| --- | --- | --- |
| `PHYSICS` | One field equation | nothing |
| `COUPLING` | Terms linking physics | physics modules |
| `APPLICATION` | A field's physics, materials, examples | physics and coupling modules |

## 2. Copy the layout

```text
modules/<name>/
├── pyproject.toml
├── README.md
├── src/omphys_<name>/
│   ├── __init__.py
│   ├── manifest.py
│   ├── domain/                 # declarative physics, pure Python
│   └── infrastructure/
│       └── fenicsx/            # weak forms (UFL), lazy imports
├── benchmarks/                 # MMS + analytical solutions
├── docs/                       # README pointing to the module's pages in the main docs
└── tests/
```

## 3. Write the manifest

```python
from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="electric",
    version="1.0.0",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=1.0,<2",
    summary="Electric currents and electrostatics",
    physics=("electric_currents", "electrostatics"),
)
```

### Describe the physics

In `domain/`, describe each physics declaratively with a `PhysicsInterface`:
the fields it solves for, the boundary conditions and sources a model may set
(with the unit and bounds of each parameter), and the material properties it
reads. The core validates every model against it, so the module only writes
the weak forms.

```python
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    ParameterSpec,
    PhysicsInterface,
    SourceType,
)
from omphys.domain.shared import Identifier as I, Quantity

ELECTRIC_CURRENTS = PhysicsInterface(
    name=I("electric_currents"),
    variables=(FieldVariable(I("potential"), "V"),),
    boundary_condition_types=(
        BoundaryConditionType(
            I("potential"), BoundaryConditionKind.DIRICHLET, (ParameterSpec(I("potential"), "V"),)
        ),
        BoundaryConditionType(
            I("current_density"),
            BoundaryConditionKind.NEUMANN,
            (ParameterSpec(I("current_density"), "A/m**2"),),
        ),
    ),
    source_types=(SourceType(I("current_source"), (ParameterSpec(I("density"), "A/m**3"),)),),
    material_properties=(
        ParameterSpec(I("electrical_conductivity"), "S/m", minimum=Quantity.of(0, "S/m")),
    ),
    degrees=(1, 2),  # element degrees a model may choose; P1 only if omitted (ADR 0017)
)
```

A model chooses the degree with `discretization: {degree: 2}`; without it, 1, or the
lowest degree listed if 1 is not, or the physics' `preferred_degree`. The FEniCSx
formulation builds the spaces of its fields with `context.degree`, so list a
degree in `degrees` only once the formulation does so and your MMS test checks
that degree's convergence rate.

The graphical interface makes what it shows from the names: `electric_currents` reads "Electric
currents". Give a `title` (one line, up to 40 characters) only where the name does not read well,
to anything declared with a name: `SourceType(I("specific_absorption_rate"), ..., title="Specific
absorption rate (SAR)")`. A `PhysicsOption` takes `choice_titles`, pairs of a choice and its title.
Give the physics its `area` too, a lowercase name (`heat`, `solid`, `fluid`, `electromagnetics`,
`chemistry`, `mathematics`), by which it is grouped. The model file and the results always use the
names.

A physics, a boundary condition, a source and a coupling take `synonyms` too: the few other words that
someone would type to find it, in lowercase, such as `synonyms=("voltage", "electrode")` for an electric
potential. Leave out the words of the title and of the name, which are searched already.

A boundary condition takes a `symbol`: what the interface draws where it is, by what it does and not by
its name, such as `symbol="fixed"` or `symbol="force"`. The docstring of `BoundaryConditionType` lists those
there are, and how the direction of an arrow comes from the parameters. Without one, or with one that the interface
does not know, the symbol is that of its kind (a value, a flux, an exchange, a contact).

### Titles and descriptions in other languages

Write them in English in the code. A translation is a file of your package, named by the language,
with the English text of each title and description as the key (ADR 0073):

```json
{
  "Heat flux": "Fluxo de calor"
}
```

Save it as `src/omphys_<name>/locales/pt_BR.json` (`es.json` for Spanish) and name the folder in the manifest:
`ModuleManifest(..., locales="omphys_<name>:locales")`. What is not in the file is shown in English,
so it can be filled in little by little. Keep names in double backquotes as they are. For Portuguese, use
the [terms of the project](../reference/portuguese-terms.md). In this repository,

```bash
uv run python scripts/translations.py                 # how much of each file is translated, by language
uv run python scripts/translations.py --missing heat  # the texts that are left, ready to fill in
uv run python scripts/translations.py --language es   # only one language
```

A module of this repository has a file for each language of the interface: the tests ask for all of them.
When you change an English text, change it in the files too: the tests refuse a translation whose
English text is gone.

The messages of your checks go in a file of their own, `locales/pt_BR.messages.json`, one line for
each kind of sentence, with places for what changes in it:

```json
{
  "{0} must be at least {1:value}, got {2:value}": "{0} deve ser no mínimo {1}; recebido {2}"
}
```

Write the message as your code makes it, without what the program puts before it (`physics heat: `).
`{0}` takes one name, `{0:names}` a list of names, `{0:value}` a number, a list or a map,
`{0:unit}` a unit, `{0:path}` the path of a file and `{0:file}` what was given as its name; the
places are numbered in the order of the English text. The other kinds are listed in
`gui/src/omphys_gui/model/messages.py`. Put there too the names of the results your physics writes, in words: fields, flows,
quantities and marks of the modes, as `"heat flow": "fluxo de calor"` for `heat_flow`. Only the
graphical interface uses this file.

The errors and the notes of a run go in the same file, one line for each sentence: a message with
`; ` or `. ` between its sentences may have one line for each. For the modules of this repository,
`scripts/tests/test_run_messages.py` fails with what is missing, and
`python scripts/run_messages.py --missing` lists it.

A physics may also declare (ADR 0027; the heat module's `surface_to_surface`
uses all of them):

- `discretization_sections`: named blocks of its own numerical settings under
  `discretization`, each with a `read` function (`DiscretizationSection`);
- `rules`: checks over the whole setup that return errors, warnings or notes
  located at a field (`SetupRule`, `Finding`);
- `step_rules` and `model_rules`: the same with each study step that solves the
  physics (`StepRule`), and with the whole model besides (`ModelRule`, whose paths
  start at the root of the file). Raise the findings of a rule in the formulation
  too, so that a script that calls the solver gets the same refusal;
- `level_advice`: for a scalar field whose equation has only its derivatives, what a person may
  give so that its value is fixed, in a few words. The solver then refuses a stationary step where
  fluxes alone act on a part of the domain (ADR 0086); nothing else is needed;
- `minimum` and `maximum` of a material property, or of a parameter of a condition or a source
  (`ParameterSpec`): the least and the greatest value with which your equations hold.
  `omphys validate` refuses a constant or a table past them, and a run warns of an expression that goes
  past them in the solution (ADR 0090). Give none to a property that may be negative;
- `result_rules`: what the solved field may not look like, for a note of the run (`ResultRule`,
  `SolvedField`): the limits of your model, with a margin. Say nothing where it is not certain;
- `total_of` on a condition type that gives a total over its boundaries (a force in N): the type that
  gives the same per unit area. The core refuses the two on one boundary, and
  `FenicsxContext.spread` divides the total by the measured area (ADR 0092);
- `with_essential=True` on a non-essential condition type that may share a
  boundary with a fixed value;
- `unsolved="..."` on a condition type that `omphys validate` checks before
  `omphys run` can solve it (the run refuses it with that text);
- `options`: choices among named alternatives that a model makes once under the
  physics' `options` block (`PhysicsOption`, ADR 0034; the solid's
  `material_model`); the formulation reads them with `setup.option(name)`;
- `boundary_flows`: the names of the consistent flows (`BoundaryReaction`) that the
  formulation reports, such as `heat_flow`, without the component of a vector. The
  [interface](use-the-gui.md) offers them where a co-simulation sends a flux (ADR 0053). It is
  optional and nothing is checked against it; without it the name is free text. A physics
  configured by the model has the same field in `ConfigurablePhysics`;
- `boundary_integrals`: the names of what else it reports on its boundaries (`BoundaryIntegrand`), such as
  `enthalpy_flow`. An integral of `output.boundary_integrals` cannot take a name of either list (ADR 0093);
- `parameters`: values that belong to the physics as a whole, written once under
  the physics' `parameters` block (a tuple of `ParameterSpec`, ADR 0027 section
  2; e.g. the blood properties of a bioheat physics). The core checks names,
  units, bounds and expressions (`varies_in`) and converts to SI; an optional
  one may have a `default`. The formulation reads them with
  `setup.parameter(name)` (the value given, else the default, else `None`) and
  turns them into UFL with `context.value(...)`, like a source parameter.

## 4. Publish the entry point

```toml
[project.entry-points."omphys.modules"]
electric = "omphys_electric.manifest:MANIFEST"

# One entry per physics interface (ADR 0012); the name must match the interface name.
[project.entry-points."omphys.physics"]
electric_currents = "omphys_electric.domain.electric:ELECTRIC_CURRENTS"
```

A `COUPLING` module publishes its coupling interfaces and their FEniCSx terms
instead (ADR 0018; `modules/multiphysics` is the example):

```toml
[project.entry-points."omphys.couplings"]
joule_heating = "omphys_multiphysics.domain.joule_heating:JOULE_HEATING"

[project.entry-points."omphys.fenicsx.couplings"]
joule_heating = "omphys_multiphysics.infrastructure.fenicsx:JOULE_HEATING_FENICSX"
```

A coupling checks its own setup with `rules` and the setup against the whole model with
`model_rules`, as a physics does.

A module may publish laws of material properties, which a model file names with `model:`
(ADR 0068; `omphys_bio.domain.electroporation` is the example). Each is a `PropertyLaw`: the
property it gives, its parameters (`ParameterSpec`), the expressions it reads (`LawInput`) and
a pure function that returns the text of the expression:

```toml
[project.entry-points."omphys.property_models"]
my_law = "omphys_mine.domain.laws:MY_LAW"
```

A module that couples Omphys to another program publishes, by co-simulation type
(ADR 0053; `modules/cosim` is the example), a `CoSimulationType`, which reads the settings
of the `co_simulation` block and may check the model, and a callable that takes the model
and returns a `TimeWindowParticipant`: the time march asks it for the length of each
window, for the external fields before every solve and, after each step, whether to go on
or to solve the window again.

```toml
[project.entry-points."omphys.cosimulation"]
my_type = "omphys_mine.domain:MY_TYPE"

[project.entry-points."omphys.fenicsx.cosimulation"]
my_type = "omphys_mine.infrastructure.fenicsx:create_participant"
```

A callable with a method `check_files(model, folder)` gets the files of the type checked by
`omphys validate`, without the other program installed.

Declare the keys the type adds, as `CoSimulationKeys`: a quantity as a `ParameterSpec`, a text, a
choice or a number as a `SettingSpec`. They then are in the complete schema
(`omphys schema --modules`) and are fields of the forms of the [interface](use-the-gui.md). The
declaration must have every key that the reader takes. It is optional: without it, the schema
leaves the block open.

```python
KEYS = CoSimulationKeys(
    block=(SettingSpec(Identifier("mode"), "how it runs", choices=("fast", "exact")),),
    interface=(ParameterSpec(Identifier("current"), "A", description="positive on discharge"),),
    place=ExchangePlace.REGIONS,
    read_flags=(FlagSpec(Identifier("mean"), "the value is a mean over the window"),),
)
MY_TYPE = CoSimulationType("my_type", read_settings, keys=KEYS, description="What it does.")
```

The core does not check the values: the reader does, best from the same declaration (`choices`,
`SettingSpec.takes`), and a test should compare both (`modules/battery/tests` has one).
`read_flags` are the keys that an entry of `read` takes beside `name`, `unit` and `vector`;
`flux_forms`, the ways to give a boundary flow in `write`, of which one is `true`
(`modules/cosim` has both).

An interface of the block names `boundaries`, for fields on a surface, or `regions`, for a
program without space that exchanges one number per quantity (ADR 0065). What the
interface reads is then an `ExternalScalar`, the same in all its regions, which the sources
there read by name, and `RegionExchange` gives the participant what it needs:

```python
exchange = RegionExchange(context, interface.regions)
mean = exchange.mean(state)  # volume mean of the field, e.g. in K
heat = exchange.from_root(lambda: cell(mean))  # the other program runs on process 0 only
context.external["q_cell"].set(exchange.density(heat))  # W to W/m^3: the integral is `heat`
```

The volume is that of the mesh, with the weight of an axisymmetric model, so the total
given is the total the equations receive. A type that only knows boundaries must refuse
`regions` in its reader, as `omphys-cosim` does.

### Change the keys the module reads

A change that would break existing model files (a key of its blocks renamed or removed, a
default that changes the result) raises `schema_version` in the manifest and comes with a
migrator from the version before (ADR 0056; `omphys_solid.migrations` is an example). The migrator changes only
the blocks whose `type` is of the module, and does not set the version:

```python
from omphys.application.dto.migration import Migrator, rename_key


def _rename_flux(document):
    for block in document["physics"].values():
        if block["type"] == "my_physics" and "flux" in block:
            rename_key(block, "flux", "heat_flux")  # keeps its place and its comment
    return []  # notes for the user


MIGRATORS = (Migrator("mine", 1, "flux is now heat_flux", _rename_flux, examples=(...)),)
```

```toml
[project.entry-points."omphys.migrations"]
mine = "omphys_mine.migrations:MIGRATORS"
```

Test every step with `check_examples`. `omphys modules` reports a version with a missing step.

A model then needs `schemas: {mine: 2}` for the new version; without it, it is read as the old one.
A step released together with a new `schema_version` of the core says so (`core=3` in the `Migrator`),
and the files of that version need nothing more (ADR 0091).

## 5. Register it in the workspace

Add the folder to `[tool.uv.workspace] members`, the package to
`[tool.uv.sources]` and to the root `dependencies`, the `src` path to Ruff and
mypy, the package to `[tool.importlinter] root_packages`, and copy the
"Heat module layers" contract. Then:

```bash
uv sync
uv run omphys modules        # the new module must appear with "ok", and its interfaces below
uv run lint-imports
```

## 6. Verify before merging

- Manufactured solution with the expected convergence rate for every degree in
  `degrees` (P1 → 2, P2 → 3, P3 → 4 in L2 for a second-order scalar equation).
- At least one analytical solution.
- Theory page with strong form, weak form, assumptions and references, in the main
  documentation (`docs/theory/`), plus a tutorial in `docs/tutorials/`.
