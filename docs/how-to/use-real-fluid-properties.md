# Use real-fluid properties

`omphys fluid` writes a material file with the density, heat capacity, thermal conductivity
and viscosity of a real fluid, tabulated in temperature at one pressure. The values come from
[CoolProp](http://www.coolprop.org) (137 pure and pseudo-pure fluids). The reasons for this
design are in [ADR 0059](../adr/0059-real-fluid-properties-from-coolprop.md).

Only this command needs CoolProp; reading and running a model with the file does not:

```bash
pip install "omphys[fluids]"
```

The engine image and the installers hold it from 1.1.0 on. In a conda environment with
dolfinx 0.11 use `pip` too: conda-forge builds `coolprop` with a newer `fmt` than dolfinx
accepts, so `conda install coolprop` finds no solution there (checked on 2026-12-24).

## Write the file and use it

In the folder of the model:

```bash
omphys fluid CO2 --pressure "20 bar" --temperature "20 degC" "200 degC"
```

```text
ok  materials/fluids/carbondioxide.yaml
    ...
    use it in a model with library: fluids/carbondioxide
```

`omphys run` searches the folder `materials/` next to the model, so the model only names the
file:

```yaml
materials:
  gas:
    library: fluids/carbondioxide
    regions: channel
```

The pressure is absolute. The fluid is CoolProp's name or one of its aliases (`Water`, `R718`);
[its site lists them](http://www.coolprop.org/fluid_properties/PurePseudoPure.html). `--id` and
`--library` change the name and folder, and `--property` (repeat it) limits what is written.
All the options are in the [command line reference](../reference/cli.md).

## Choose the interpolation error

`--tolerance` is the largest relative error of the straight line between two points, 0.001 by
default. The points follow from it, closer where the property bends, and the file records the
error measured. The equations have their own uncertainty, often larger (up to a few per cent for
viscosity and conductivity), so a much smaller tolerance rarely makes the result better; it
does make the tables longer, and compiling the model slower.

## When a range is refused

- **Phase change.** Water at 1 atm from 20 °C to 120 °C boils on the way. The message gives the
  range of each phase; write one file for each, with its own `--id`.
- **Critical region.** Near the critical point the properties change too sharply for a table.
  Ask for a range on one side of it, or another pressure.
- **Limits.** The range goes beyond the equation of state or below the freezing point.

Outside the range of the file a run keeps the end value and warns, as with any table
([run a model](run-a-model.md)).

## Check before you trust it

- The viscosity and conductivity equations may hold over a shorter range than the density's,
  and CoolProp does not say so. Look at the publication the file cites when you go to extremes.
- The command warns when CoolProp does not know where the fluid freezes, and when it lacks a
  property. Give the missing property in the model, with its reference.
- Heat transfer in a fluid that moves by itself (natural convection) is not conduction, however
  good the properties are.
