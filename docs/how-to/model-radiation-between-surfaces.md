# Model radiation between surfaces

Surfaces that see each other (an oven, a vacuum furnace, an electronics box, concentric
shields) exchange heat by radiation: each receives part of what every other surface
emits and reflects. In Omphys that is the `surface_to_surface` condition of heat
transfer (grey, diffuse, opaque surfaces; ADR 0022). Radiation to the open
surroundings only is the simpler `radiation` condition.

## 1. Mesh the solids, not the gap

Mesh only the solid parts. The space between the radiating surfaces is not meshed (a
transparent, non-participating medium such as vacuum or a gas whose own absorption is
negligible). Name each radiating boundary in the geometry.

## 2. Group the surfaces into enclosures

Give every radiating boundary a `surface_to_surface` condition with its `emissivity`.
Surfaces that can see each other belong to one `enclosure` (by default all conditions
share the enclosure `default`); pairs across enclosures are never computed.

```yaml
boundary_conditions:
  - {type: surface_to_surface, boundaries: heater_surface, emissivity: 0.85}
  - {type: surface_to_surface, boundaries: [wall_top, wall_bottom], emissivity: 0.6}
  - type: surface_to_surface
    boundaries: door
    emissivity: 0.1
    ambient_temperature: 20 degC     # the door also sees the outside
```

A surface without `ambient_temperature` must be *closed*: the other surfaces of its
enclosure cover its whole view. If they cover less than 98 % (`closure_tolerance`) the
run stops and names the surface: add the missing surfaces or give it
`ambient_temperature`.

Radiating boundaries may also carry `temperature`, `convection` or `heat_flux`
conditions; not `radiation` (that would count the radiation twice).

## 3. Choose the patches

`discretization.surface_to_surface.patches` sets where the irradiation is uniform:

| `patches` | Use it for |
|---|---|
| `facets` (default) | Accurate irradiation along each surface; the cost grows with the square of the radiating facets (limit `max_patches`, 20 000). |
| `{size: 50 mm}` | Large meshes: facets grouped into nearly flat patches of about that size. |
| `boundaries` | Lumped (textbook) enclosures, each surface isothermal. |

Between round surfaces, add `mesh.geometric_order: 2` and `discretization.degree: 2`. The areas
and the view factors are then those of the curved facets, so fewer cells are needed. The
view factors of the same number of facets take longer (about three times on two concentric spheres).

The view factors are cached in `results/<name>/cache/`; a second run with the same
radiating geometry and settings reads them.

## 4. Stationary or transient

Both work. In a transient step the radiation enters the θ scheme at both time levels
(the irradiation of `u^n` is computed at the start of each step), Newton's method uses
the exact Jacobian, and adaptive steps work as for any other nonlinear term. Keep
`irradiation: exact` (the default); `lagged` is refused in transient steps. Example:
`examples/thermal/radiant_oven/warm_up.yaml` (the oven warming up for two hours).

## 5. Read the results

`omphys run` prints, per enclosure, the patches, the view factor time and cache, the
corrections made to the factors and the radiosity solves. Per boundary the manifest
gives `net_radiation` (W, or W/m in plane 2D) and the consistent `heat_flow`; in a
closed enclosure the net radiation sums to zero. See `examples/thermal/radiant_oven`
and the model-file reference ([Surface-to-surface radiation](../reference/model-physics.md#surface-to-surface-radiation)).
