# Iris across the width of a WR-90 guide, with air and with losses

- **Reference:** mode matching, a method without mesh or elements, and NGSolve 6.2.2608 with Netgen
  6.2.2608, both open source (LGPL-2.1-only). Everything in this case is public.
- **Question:** are the S-parameters of `omphys-rf` (ADR 0072), in modulus and phase, right for a
  field that varies over the width **and** the height of the guide, and for a load with losses? The
  iris of [`waveguide_iris_reference`](../waveguide_iris_reference/README.md) does not vary over the
  height.

## Problem

A guide of 22.86 mm x 10.16 mm full of air, with metal walls without losses. In the middle, a metal
wall of 2 mm leaves a slot of 4 mm at the floor, across the whole width (a capacitive iris). A port
at each end, 20 mm from the wall. Seen from the side:

```text
z = 10.16  +-----------------###-----------------+   ### metal wall, x from 20 to 22
           |                 ###                 |
           | port 1          ###          port 2 |
z = 4      |                 ---                 |
           |                 :::                 |   ::: slot, the whole width
z = 0      +-----------------:::-----------------+
           x = 0                            x = 42 mm
```

Two cases: the slot with **air**, and **lossy**, full of a dielectric with relative permittivity
4 - 1j. TE10 comes in at port 1; S11 and S21 at 8.5, 10 and 12 GHz. In all three methods: time factor
$e^{+j \omega t}$, reference planes at the faces of the ports. The field is singular at the two edges
of the wall.

## Said before measuring

Written on 2026-12-28 before any run of Omphys. The rule: a limit of the Omphys meshes more than 2e-3
away from the other two, or an error that stops falling with the mesh, is a suspected defect.

| | Expected |
| --- | --- |
| Mode matching, all the modes less half | below 1e-5 |
| NGSolve, order 5 less order 4 | 1e-5 to 5e-5 |
| Omphys, 0.2 mm at the edges and 3 mm elsewhere, air | 1e-3 to 3e-3, order 4/3 |
| The same, lossy | below 1.5e-3, order near 1.6 |
