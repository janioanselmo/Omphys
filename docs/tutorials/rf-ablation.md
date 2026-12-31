# Radiofrequency ablation of liver

In this tutorial you heat liver with a needle electrode, as in the treatment of
a liver tumour by radiofrequency (RF) ablation: the current heats the tissue
(Joule), blood carries heat away (Pennes), the heated tissue dies (Arrhenius
damage) and its blood flow stops, and the tissue conducts better as it heats,
σ(T). The model is `examples/bio/rf_ablation/model.yaml`; its README lists the
sources of every value. It needs the modules `omphys-electric`, `omphys-bio`
and `omphys-multiphysics`. Read [Joule heating of a copper wire](joule-heating-wire.md)
first: the coupling and the fixed point are the same; the theory is in
[Bioheat transfer](../theory/bioheat.md).

## 1. The geometry

The needle is a rod 1.5 mm across, of which the lowest 10 mm are bare metal.
Around it the problem is axisymmetric, so the model is the (r, z) section of a
liver cylinder 20 mm in radius and 40 mm tall, with the needle cut out. The
section is a STEP file written by `make_step.py` (Gmsh); the model selects its
edges by box and line:

```yaml
geometry:
  space: 2d_axisymmetric
  regions: [liver]
  boundaries: [active_tip, side, bottom, top]
  source:
    cad: liver.step
    regions: {liver: Liver}
    boundaries:
      active_tip: {box: [[0 mm, 15 mm], [0.75 mm, 25 mm]]}
      side: {line: {r: 20 mm}}
      bottom: {line: {z: 0 mm}}
      top: {box: [[0.75 mm, 40 mm], [20 mm, 40 mm]]}
```

The insulated shaft and the axis are not selected: no current and no heat
cross them.

## 2. The tissue and σ(T)

The liver comes from the library, with its perfusion, metabolic heat and
Arrhenius pair. Its conductivity is replaced: the library's is measured below
100 Hz, and RF ablation runs near 500 kHz. Most ablation models take
σ(T) = σ₀ [1 + α (T − 37 °C)] with α = 2 %/°C, a line, which a two-point
table gives exactly:

```yaml
materials:
  liver:
    library: bio/liver
    regions: liver
    properties:
      electrical_conductivity:
        table:
          temperature: [37 degC, 100 degC]
          value: [0.134 S/m, 0.30284 S/m]      # 0.134 * (1 + 0.02 * 63)
        reference: rf_conductivity
```

From Python, `omphys_bio.domain.conductivity.linear_in_temperature` builds the
same table from σ₀, α, T₀ and the last temperature, in any units.

## 3. Physics, coupling and study

`electric_currents` holds the tip at 22 V and grounds the far faces;
`bioheat` holds them at 37 °C, with `options: {thermal_damage: arrhenius,
perfusion_damage: exponential}`: Ω accumulates where the tissue is hot, and
the perfusion falls as e^(−Ω). The `joule_heating` coupling feeds σ|∇V|² into
the bioheat equation; because σ reads the temperature, the two physics form a
coupled group, solved to a fixed point at each of the 24 steps of 5 s.

The current crowds at the two ends of the bare tip, so the mesh is finer there, and both physics take
`discretization: {degree: 2}` and the study `scheme: crank_nicolson`:

```yaml
mesh:
  max_size: 1 mm
  refinements:
    at_the_tip: {boundaries: active_tip, size: 0.2 mm}
```

## 4. Run and check

```bash
omphys run examples/bio/rf_ablation/model.yaml
```

The liver comes from the material library of Omphys (`data/materials/bio`). It
takes about 25 s. In `examples/bio/rf_ablation/results/rf_ablation/manifest.json`:

- `boundary_quantities`: the current through `active_tip`, −0.13061 A (leaving
  the electrode), comes back through `side`, `bottom` and `top`; their sum
  equals it to six digits;
- the coupling's `joule_power`, 2.8735 W, equals U I = 22 V × 0.13061 A: the
  power the generator delivers is the heat the tissue receives;
- `fields`: the temperature peaks at 89.3 °C, at the end of the needle;
- `region_quantities`: `lesion_volume`, 0.676 cm³, the volume where Ω ≥ 1.

The manifest also warns that the liver's thermal values are given at 37 °C
only: the library has no temperature-dependent thermal data for liver yet.
Open `ablation_tissue_thermal_damage.xdmf` in ParaView (Xdmf3 reader) and
threshold Ω at 1 to see the lesion, elongated along the bare tip.

## What next

- Take the `refinements` and both `discretization` lines out and use `scheme: backward_euler`: the model
  runs in 7 s, but its lesion is 9 % larger than the converged one, 0.676 cm³. Always refine once to know
  ([comparison with another program](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/rf_ablation_reference/README.md)).
- Raise the voltage until the tissue reaches 100 °C: above it the tissue
  boils and σ drops, which this model does not describe.
- Compare `perfusion_damage: none` and `stasis`: the lesion grows when the
  blood stops carrying the heat away.
