# Material library

One YAML file per material, grouped by field:

```text
data/materials/
├── metals/
├── ceramics/         # glasses and technical ceramics
├── polymers/
├── fluids/
├── bio/              # soft tissues
└── ...
```

Every property must have a value with a unit, a validity range and a citable
reference (RNF-04). Copy [`_template.yaml`](_template.yaml). Values are reviewed
in the pull request against the cited source; never add a value without one.
Write assumptions (e.g. a temperature the source does not state) as comments at
the top of the file.

After adding or changing a file, regenerate the reference page
(`docs/reference/materials.md`):

```bash
uv run python scripts/materials_doc.py
```

For a real fluid, `omphys fluid` writes the file from CoolProp, with its references
(ADR 0059, `docs/how-to/use-real-fluid-properties.md`).

`core/tests/unit/infrastructure/test_material_data.py` loads every file and checks
units, ranges and references; property names must be those the physics read (the
list is in the test).
