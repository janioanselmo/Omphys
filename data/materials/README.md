# Material library

One YAML file per material, grouped by field:

```text
data/materials/
├── metals/
├── polymers/
├── semiconductors/
├── fluids/
└── ...               # modules may ship their own libraries (e.g. bio/ tissues)
```

Every property must have a value with a unit, a validity range and a citable
reference (RNF-04). Copy [`_template.yaml`](_template.yaml). Values are reviewed
in the pull request against the cited source; never add a value without one.
