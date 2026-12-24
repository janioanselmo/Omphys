# ADR 0059: Real-fluid properties are written to a material file by `omphys fluid`, from CoolProp

- **Status:** Accepted (under the author's standing pre-approval, 2026-12-23)
- **Date:** 2026-12-23
- **Ticket:** `FLUID_PROPERTIES_COOLPROP`
- **Relates to:** ADR 0050 (third-party tools), ADR 0024 (tables, departures from their
  range), ADR 0045 (properties as expressions), ADR 0005 (units)

## Context

The density, heat capacity, conductivity and viscosity of a fluid depend on temperature
and pressure through long published equations. The library has two fluids, water and air
at 1 atm, copied by hand into tables; any other fluid, pressure or range means finding
the values, choosing the spacing and typing them. CoolProp evaluates the reference
equations of 137 pure and pseudo-pure fluids.

Checked on the web on 2026-12-23, for ADR 0050:

| Item | Found |
| --- | --- |
| Licence | MIT, "Copyright (c) 2012-2018 Ian H. Bell and other CoolProp developers" ([LICENSE](https://github.com/CoolProp/CoolProp/blob/master/LICENSE)): class 1, permissive |
| Version | 8.1.0, 2026-11-23 ([PyPI](https://pypi.org/project/CoolProp/)); 8.0.0 on 2026-06-27 |
| Wheels | `cp312-abi3`, which serves Python 3.12 and later: Linux x86-64 and aarch64 (manylinux2014), Windows x86-64, x86 and arm64, macOS 11 x86-64 and arm64; only dependency NumPy |
| conda-forge | 8.1.0 for `linux-64`, `osx-64`, `osx-arm64`, `win-64` ([package](https://anaconda.org/conda-forge/coolprop)) |
| Citation asked for | I. H. Bell, J. Wronski, S. Quoilin, V. Lemort, *Ind. Eng. Chem. Res.* 53(6), 2498-2508, 2014, [doi:10.1021/ie4033999](https://doi.org/10.1021/ie4033999) |

## Decision

A command, `omphys fluid`, evaluates CoolProp once and writes an ordinary material library
file: one table in temperature per property, at one pressure. Models, the schema, the
solver and MPI runs do not change, and running a model never needs CoolProp.

```bash
omphys fluid Water --pressure "1 atm" --temperature "280 K" "370 K"
# materials/fluids/water.yaml; in the model: library: fluids/water
```

### 1. Where the code goes

- `application/ports/fluids.py`: the port `FluidPropertySource`, a fluid at one pressure as
  a function of temperature, in SI.
- `application/use_cases/tabulate_fluid.py`: range checks, tables and the record.
- `domain/materials/tabulation.py`: the choice of table points, for any function.
- `infrastructure/fluids/`: the CoolProp adapter, the only place that imports it, inside the
  functions; `infrastructure/material_db/yaml_writer.py`: the file.
- `interfaces/fluids.py` (`fluid_material`) and `interfaces/cli/fluid.py`.

CoolProp is the extra `fluids` of the core (`pip install "omphys[fluids]"`), and is in the
development group so that CI runs the tests. The core still knows no physics: property names
are data, as in the library files, and nothing in it solves or interprets them.

### 2. Table spacing

The user gives the largest relative error of the linear interpolation (`--tolerance`, 1e-3 by
default, 1e-6 to 0.1). The range starts as 4 equal intervals; an interval is halved while the
line between its ends is further than that from CoolProp at any of 15 points inside it. The
values are rounded to 8 digits first, so the error is that of the numbers in the file. Each
property has its own points. The largest error measured goes into the file with the number of
points. More than 200 points in a table is refused: the backend writes a table as nested
conditionals, so the generated code grows with them (first run of a small transient model with
up to 9, 79 and 172 points per table: 5.5, 8.1 and 42 s of CPU, mostly compiling, on a loaded
machine).

The tolerance covers the interpolation only. The uncertainty of the equations themselves is
in the references the file cites, and is often larger (up to a few per cent for transport
properties).

### 3. What the file records

The fluid's name, the phase, the pressure, the range, CoolProp's version, the command that
writes the file again, the error asked for and measured, and for each property the publication
of its equation (from CoolProp's own bibliography, with DOI) and CoolProp's paper. `valid_for`
has the temperature range and the pressure. There is no date: the same input and CoolProp
version give the same file. A file with other content is replaced only with `--force`.

### 4. Phase changes and the critical region

A table never crosses a discontinuity. The range is refused, with the ranges to ask for
instead, when

- it touches the saturation temperature at the pressure (for a pseudo-pure fluid, any part of
  the interval from bubble to dew point): two files, one per phase;
- it enters the critical region: temperature within 0.98 to 1.05 of the critical one **and**
  density within 0.7 to 1.4 of the critical one. The box is our choice, not CoolProp's. Heat
  capacity and conductivity diverge at the critical point, and the equations are least certain
  around it. The density keeps low-pressure gas at the same temperature out of it;
- it leaves the temperature limits of the equation of state, or is below the freezing curve.
  CoolProp has no such curve for most fluids; the command then warns that freezing was not
  checked.

We refuse rather than split by ourselves, since a material in Omphys is one phase: which file
goes to which region is the modeller's decision.

### 5. Outside the range

The same as any table (ADR 0024): the end value is held (`extrapolation: constant`) and the
run warns, with the departure in the manifest.

## Alternatives considered

- **A live source resolved when the model is read** (`source: {fluid: Water, pressure: ...}`):
  shorter models and any pressure, but a new key in the schema, CoolProp needed in every
  engine environment and on every machine that reads the model, results that change with the
  version installed, and values that nobody sees or reviews. It can be added later on top of
  the same port and use case.
- **CoolProp called during assembly:** exact and a function of a pressure field, but the forms
  are compiled code and cannot call it at the quadrature points; the Newton derivative would
  also be missing.
- **A module of data (`omphys-fluids`):** a package and an entry point to hold no physics
  interface; ADR 0008 has no such kind.
- **Uniform spacing:** simpler, but it needs either many points or an error nobody knows. For
  water between 280 K and 370 K at 1e-3 the viscosity needs 35 points and the density 5.
- **Tables in temperature and pressure:** `table` has one variable; no module has a pressure
  field yet.

## Consequences

- 137 fluids become available at any pressure of their equations, with units, references
  and a known interpolation error; the files can be reviewed and versioned.
- A model with a pressure that varies a lot needs one file per pressure level.
- CoolProp does not tell the range of the transport equations, only that of the equation of
  state, so the command cannot refuse a temperature beyond them. The how-to says so, and the
  file cites each publication.
- CoolProp takes the molar mass of air as 28.96546 g/mol; the publication of its equation of
  state has 28.9586 g/mol. Molar values agree, and values per kilogram differ by 0.024 %.
- **Verification:** water against IAPWS-95 tables 7 and 8 and the NIST Chemistry WebBook at
  1 MPa (within 2e-5, the digits of the table); dry air against Lemmon et al. (2000), table A2
  (molar density within 5e-5, heat capacity within 2.5e-4, the digits of the table), and
  against the separate correlations of Kadoya et al. (1985) (viscosity within 0.2 %,
  conductivity within 0.7 %); the error reported against a dense scan. In a transient model of
  a water layer (`modules/heat/tests/integration/test_heat_fluid_tables.py`), tables at 1e-3 give the temperatures of
  tables at 1e-5 within 3.9 mK over a difference of 80 K, and the heat flux within 3.3e-4; the
  steady flux with the finer tables equals the Kirchhoff integral to 2e-9.

## Open questions

1. Should the engine environments (conda, image, installers) include CoolProp? For now they do
   not: the command says how to install it. If they do, it enters the licence inventory
   (ADR 0050, rule 5). **Accepted by the author on 2026-12-24:** the engine image and the
   installers carry CoolProp, from PyPI pinned in `uv.lock`; `environment.yml` says why not from
   conda-forge.
2. Is the critical-region box right for everyday use, or should `--force` allow it?
3. Should the shipped `fluids/water` and `fluids/air` be written by this command? They are
   left as they are: their values were reviewed.
4. Incompressible liquids and brines (glycol mixtures) and humid air are in other parts of
   CoolProp, with a concentration as a further input. Not covered here.
