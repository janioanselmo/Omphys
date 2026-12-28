# A window in a waveguide

In this tutorial you send a microwave along a metal pipe, put a plug of plastic in its way, and find
the frequency at which the plug lets everything through, as if it were not there. You build the
model piece by piece, choose the mesh, solve it over a band of frequencies and compare the result
with a calculation by hand.

The model is `examples/rf/waveguide_window/model.yaml`. It needs only `omphys-rf`. No knowledge of
microwaves is assumed, but do [Your first heat conduction simulation](first-heat-simulation.md)
before this one: it explains the parts that every model file has.

```{note}
`omphys-rf` is in the repository only: not on PyPI yet, nor in the installer. Install Omphys from a
checkout ([Use Omphys on Windows](../how-to/use-on-windows.md) has the steps; `scripts/setup-wsl.sh`
installs every module). `omphys modules` must list `rf`.
```

Run every command from the repository root.

## What you will build

A **waveguide** is a metal pipe that carries microwaves. This one is a WR-90, 22.86 mm wide and
10.16 mm high inside, the usual size from 8 to 12 GHz. The wave enters at one end, **port 1**, and
leaves at the other, **port 2**. In the middle, a plug of PTFE 12 mm thick fills the pipe. Such
plugs are real: they keep the air or the vacuum on one side and let the wave pass, so they are called
windows.

Two numbers say what the plug does:

- **S11**: the wave that comes back to port 1, divided by the one that came in;
- **S21**: the wave that arrives at port 2, divided by the one that came in at port 1.

Both are ratios of amplitudes, so their squares are ratios of power. Metal and plastic have no losses
here: what does not come back arrives, and $|S_{11}|^2 + |S_{21}|^2 = 1$.

## 1. What to expect

A wave of frequency $f$ advances in the pipe with the phase constant

$$
\beta = \sqrt{\varepsilon_r \left(\frac{2 \pi f}{c}\right)^2 - \left(\frac{\pi}{a}\right)^2},
$$

in radians per metre, where $a$ is the width of the pipe and $\varepsilon_r$ the relative
permittivity of what fills it: 1 for air, 2.1 for PTFE. Without the plug, the root exists only above
6.557 GHz. Below this **cut-off** no wave advances.

Each face of the plug sends a part of the wave back. The part from the second face has crossed the
plug twice, and comes back with the opposite sign. When the plug is **half a wavelength** thick,
$\beta d = \pi$, the two cancel and nothing returns. Solving for $f$:

$$
f = \frac{c}{2 \sqrt{\varepsilon_r}} \sqrt{\frac{1}{a^2} + \frac{1}{d^2}} = 9.735\ \text{GHz}
$$

for $d$ = 12 mm. So S11 should fall to zero near 9.735 GHz and rise on both sides.

## 2. The geometry

```yaml
parameters:
  f: 10 GHz                  # frequency of a single run
  h: 2.5 mm                  # mesh size
  before: 12 mm              # air between port 1 and the plug
  d: 12 mm                   # thickness of the plug
  after: 12 mm               # air between the plug and port 2
  a: 22.86 mm                # width of the guide (WR-90)
  b: 10.16 mm                # its height

geometry:
  space: 3d
  regions: [air_in, plug, air_out]
  boundaries: [port_in, port_out, metal]
  source:
    shapes:                  # x along the guide, y across its width, z its height
      first: {primitive: box, size: [$before, $a, $b]}
      middle: {primitive: box, size: [$d, $a, $b], origin: [$before, 0 mm, 0 mm]}
      last: {primitive: box, size: [$after, $a, $b], origin: [$(before + d), 0 mm, 0 mm]}
    regions: {air_in: first, plug: middle, air_out: last}
    boundaries:
      port_in: first.xmin
      port_out: last.xmax
      metal: [first.ymin, first.ymax, first.zmin, first.zmax,
              middle.ymin, middle.ymax, middle.zmin, middle.zmax,
              last.ymin, last.ymax, last.zmin, last.zmax]
```

Three boxes in a row, and you draw only what the wave fills: air, plastic, air. The metal is not a
region. It is a name given to the four long sides of each box.

There are 12 mm of air on each side because a port needs the wave to arrive tidy: keep it at least
half the width of the pipe, here 11.4 mm, away from any obstacle.

## 3. The mesh

The mesh must follow the wave, so its size comes from the **wavelength in the material**,
$\lambda = c / (f \sqrt{\varepsilon_r})$. The shortest one decides: the highest frequency, in the
material with the highest permittivity.

- At 12 GHz in PTFE, $\lambda$ = 17.2 mm.
- About 5 cells per wavelength give a good result with the elements that `omphys-rf` uses by default:
  cells of 17.2 / 5 = 3.4 mm.
- The cells of a mesh in 3D come out about 1.5 times as long as `max_size`: 3.4 / 1.5 = 2.3 mm.

The model rounds this to 2.5 mm:

```yaml
mesh:
  max_size: $h
```

You need not trust this sum. The run counts the cells per wavelength and prints the result, and
in step 8 you see what a mesh that is too coarse does.

## 4. The materials, the wave and the metal

```yaml
materials:
  air:
    regions: [air_in, air_out]
    properties: {relative_permittivity: 1}
  ptfe:
    regions: plug
    properties: {relative_permittivity: 2.1}   # round value; its small losses are left out

physics:
  waves:
    type: electromagnetic_waves
    parameters: {frequency: $f}
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: metal}
      - {type: port, boundaries: port_in, number: 1, incident_power: 1 W}
      - {type: port, boundaries: port_out, number: 2}
```

- `perfect_electric_conductor` is an ideal metal: the wave bounces on it without loss.
- A `port` lets the wave in or out. Its `number` is the one in the name of the S-parameters. The
  port with `incident_power` is where the wave comes in. The other one only receives.

## 5. The study, the line and the band

```yaml
studies:
  response:
    steps:
      - type: stationary

probes:
  axis:                      # along the middle of the guide
    line: {from: [0 mm, $(a/2), $(b/2)], to: [$(before + d + after), $(a/2), $(b/2)], points: 73}

sweep:
  parameters:
    f: [8 GHz, 9 GHz, 9.5 GHz, 9.75 GHz, 10 GHz, 11 GHz, 12 GHz]
  results: ["total.waves.s_*", "total.waves.port_*"]
```

The study is `stationary` although the wave oscillates: the model solves for the amplitude and the
phase of a steady oscillation at one frequency, and these do not change in time. For a band, `sweep`
solves the model once per frequency. The frequencies are closer together where you expect the dip.

The probe reads the field along the middle of the pipe, for step 7.

## 6. One frequency first

Check the file, then solve it at 10 GHz, the value of `f` under `parameters`:

```bash
omphys validate examples/rf/waveguide_window/model.yaml
omphys run examples/rf/waveguide_window/model.yaml
```

The run takes about 15 s and 0.5 GB of memory; the very first one is longer, because it compiles the
equations. Among the lines it prints:

```text
ok  examples/rf/waveguide_window/model.yaml: 3757 cells, 999 vertices
    waves: Nédélec (first kind) elements of degree 2
    waves.s_11_modulus in total: 0.0609561 1
    waves.port_1_other_modes in total: 3.63811e-06 1
    waves.s_21_modulus in total: 0.998137 1
    note: physics waves: 5.42 cells per wavelength in region plug (0.0207 m in its material), elements of degree 2
    note: physics waves: port port_in (1): TE10 in 22.86 mm x 10.16 mm, cut-off 6.55714 GHz, beta 158.238 rad/m, ...
```

Read them in this order:

1. **The mesh**: 5.42 cells per wavelength at 10 GHz. This is 4.52 at 12 GHz, close to the 5 you
   aimed for.
2. **The ports**: `port_1_other_modes` is nearly zero, so the wave does arrive tidy and the 12 mm of
   air are enough. The cut-off is the 6.557 GHz of step 1.
3. **The result**: 6 % of the amplitude comes back. In power, 0.061² = 0.4 %. The plug is almost
   transparent at 10 GHz, as expected so near the dip.

## 7. The whole band

```bash
omphys sweep examples/rf/waveguide_window/model.yaml
```

```text
ok  point_000 (f = 8e+09 1/s): done
ok  point_001 (f = 9e+09 1/s): done
ok  point_002 (f = 9.5e+09 1/s): done
ok  point_003 (f = 9.75e+09 1/s): done
ok  point_004 (f = 1e+10 1/s): done
ok  point_005 (f = 1.1e+10 1/s): done
ok  point_006 (f = 1.2e+10 1/s): done
ok  examples/rf/waveguide_window/model.yaml: 7 point(s): 7 solved, 0 finished earlier, 0 failed
    summary in examples/rf/waveguide_window/results/waveguide_window: sweep.csv, sweep.json
```

This takes about a minute, more on a busy computer. The script `compare.py`, beside the model, reads `sweep.csv` and prints each
result next to the theory:

```bash
python examples/rf/waveguide_window/compare.py
```

```text
  GHz   |S11|    line   |S21|    line   error of S11, S21
 8.00  0.4751  0.4751  0.8799  0.8799  5.4e-05, 7.6e-05
 9.00  0.1897  0.1897  0.9818  0.9818  6.9e-05, 1.5e-04
 9.50  0.0578  0.0578  0.9983  0.9983  6.5e-05, 1.9e-04
 9.75  0.0035  0.0035  1.0000  1.0000  5.8e-05, 2.1e-04
10.00  0.0610  0.0610  0.9981  0.9981  5.1e-05, 2.2e-04
11.00  0.2466  0.2465  0.9691  0.9691  1.1e-04, 3.0e-04
12.00  0.3604  0.3601  0.9328  0.9329  3.3e-04, 4.4e-04
```

![S11 and S21 against the frequency: S11 falls from 0.48 at 8 GHz to almost zero at 9.75 GHz and rises to 0.36 at 12 GHz; the runs lie on the curves of the transmission line](images/waveguide-window-s.png)

The dip is where step 1 put it.

### The theory in the table

The columns `line` treat the pipe as a **transmission line**: a length of air, one of PTFE, another
of air, each with its $\beta$. One face reflects $r = (\beta_0 - \beta_1) / (\beta_0 + \beta_1)$,
with $\beta_0$ in air and $\beta_1$ in PTFE. Adding all the echoes inside the plug, with
$t = e^{-j \beta_1 d}$ for one crossing:

$$
S_{11} = \frac{r\,(1 - t^2)}{1 - r^2 t^2}\, e^{-2 j \beta_0 l_1},
\qquad
S_{21} = \frac{(1 - r^2)\, t}{1 - r^2 t^2}\, e^{-j \beta_0 (l_1 + l_2)} .
$$

The last factors are the paths in air, $l_1$ before the plug and $l_2$ after it, because the ports
measure at the ends of the pipe. When $\beta_1 d = \pi$, $t^2 = 1$ and S11 is zero. This is exact
here, since the plug fills the whole section. For most obstacles there is no such formula, and
the simulation is what you have.

The last two columns are the distance between the complex numbers, so they test the phase too. The
error of S11 grows towards 12 GHz, where the wave is shorter and the same mesh has fewer cells for it.

### The field in the pipe

The probe shows what the dip looks like inside:

![Electric field along the middle of the pipe. At 9.75 GHz it is flat before the plug; at 8 GHz it falls from 5 kV/m at the port to 2.4 kV/m at the plug](images/waveguide-window-field.png)

At 9.75 GHz the field is level before the plug: there is only the wave that advances. At 8 GHz the
wave that comes back adds to it in some places and subtracts in others, a **standing wave**. After
the plug both curves are level, for nothing comes back from port 2. They end at the same height by
chance: less power arrives at 8 GHz, but so near the cut-off each watt has a stronger field.

`plot.py` draws both figures (it needs matplotlib, which Omphys does not install):

```bash
python examples/rf/waveguide_window/plot.py results/figures
```

## 8. Test the dip and the mesh

First, solve at the frequency you found by hand:

```bash
omphys run examples/rf/waveguide_window/model.yaml --set 'f=9.735 GHz' -o results/dip
```

```text
    waves.s_11_modulus in total: 0.00010806 1
    waves.s_21_modulus in total: 0.999997 1
```

One part in ten thousand of the amplitude comes back. That is the size of the errors in the table: for
the mesh, it is zero.

Then see what a coarse mesh does, at the hardest frequency:

```bash
omphys run examples/rf/waveguide_window/model.yaml --set 'f=12 GHz' --set 'h=5 mm' -o results/coarse
```

```text
ok  examples/rf/waveguide_window/model.yaml: 771 cells, 265 vertices
    waves.s_11_modulus in total: 0.363326 1
    note: physics waves: 2.56 cells per wavelength in region plug (0.0172 m in its material), elements of degree 2: the mesh is too coarse for the wave; with fewer than 3.3 the field of a plane wave has an error above 5 %: reduce mesh.max_size
```

The run finishes and warns. Its S11 is off by 3.3e-3, ten times the error of the 2.5 mm mesh at this
frequency. The number still looks reasonable, which is why the note matters: **read the cells per
wavelength in every run**. When there is no formula to compare with, solve again with a smaller `h`
and see how much the result moves.

## What you learned

- Draw what the wave fills; name the metal; put a port at each end, away from the obstacle.
- Choose the mesh from the shortest wavelength, about 5 cells for each, and check the note of the run.
- S11 is what comes back and S21 what arrives; a sweep of the frequency gives their curves.
- A plug half a wavelength thick lets the wave through.

## How it is verified

`modules/rf/tests/integration/test_rf_tutorial.py` runs this sweep and compares S11 and S21, modulus
and phase, with the transmission line at every frequency. It also checks the dip and the coarse mesh
of step 8.

## Try next

- Move the dip: for a plug of 11 mm the formula of step 1 gives 10.4355 GHz. Run the model with
  `--set 'd=11 mm' --set 'f=10.4355 GHz'`.
- Give the plastic losses, make the walls of copper, open the end of the pipe or heat the plug:
  [Model a waveguide and its S-parameters](../how-to/model-a-waveguide.md).
- The equations and the limits of the module: [Electromagnetic waves](../theory/electromagnetic-waves.md).
