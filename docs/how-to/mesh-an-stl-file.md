# Mesh an STL geometry

STL files describe a part by its surface only, as triangles (facets), without
units and usually without names. Omphys reads them as the `cad` of
`geometry.source`, in `space: 3d`: each closed surface becomes a solid, Gmsh
groups the facets into faces and meshes the volume inside. Use it when the
geometry exists only as a triangulated surface (a scan, a 3D-printing file,
an export of another program); for parts made in a CAD program, STEP keeps the
exact curved faces and is better.

## 1. Look at the file

```console
$ omphys cad bracket.stl --unit mm
Solids (2):
  #1    plate                1e-07        m^3  [0, 0, 0] to [0.01, 0.01, 0.001]
  #2    insulation           2e-07        m^3  [0, 0, 0.001] to [0.01, 0.01, 0.003]
Faces (11):
  #4    -                    0.0001       m^2  [0, 0, 0] to [0.01, 0.01, 0]
  #5    -                    1e-05        m^2  [0, 0, 0] to [0.01, 0, 0.001]
  ...
  #9    -                    0.0001       m^2  [0, 0, 0.001] to [0.01, 0.01, 0.001]
  #10   -                    0.0001       m^2  [0, 0, 0.003] to [0.01, 0.01, 0.003]
  ...
```

- The unit is required: STL carries none. Coordinates are listed in m.
- A solid is a closed surface. Its name is the one after `solid` in an ASCII
  file (`solid plate` ... `endsolid plate`); without one, and in binary files,
  the file's stem.
- Faces are the groups of facets Gmsh makes (facets meeting at more than
  40 deg start a new face); their bounding boxes help to write `plane` and
  `box` selectors.

The same checks as `omphys run` apply: an open surface, a solid that crosses
itself or another, or a solid inside another stops here with a message
saying where.

## 2. Write the geometry source

```yaml
geometry:
  space: 3d
  regions: [plate, insulation]
  boundaries: [heated, cooled]
  source:
    cad: bracket.stl              # or a list: [plate.stl, foam.stl]
    unit: mm
    boundaries:
      heated: {plane: {z: 0 m}}
      cooled: {plane: {z: 3 mm}}
mesh: {max_size: 1 mm}
```

Regions without an entry take the solids named like them; a model with a
single region takes every solid. Boundaries are selected by position only
(`plane` or `box`), since STL faces have no names. Raise or lower
`feature_angle` (default `40 deg`) if Gmsh splits a smooth curved surface into
too many faces, or merges faces you want apart.

## 3. Run and check the report

```console
$ omphys run model.yaml
ok  model.yaml: 2129 cells, 594 vertices
    region plate: 1 solid(s) (plate)
    region insulation: 1 solid(s) (insulation)
    boundary heated: 1 face(s), 0.0001 m^2
    boundary cooled: 1 face(s), 0.0001 m^2
    8 outer face(s) without a boundary: natural condition
    STL geometry is faceted: the mesh follows the facets of the file
    heat.temperature: 300 to 350.003 K
    ...
```

Face #9 lies between the two solids: it joins their meshes, and a boundary
that selects it is refused.

`manifest.json` records the same under `geometry`, with the volumes and areas
computed from the facets and the file's SHA-256.

## Good to know

- **Touching solids** (a layered part) must share identical facets on the
  common face, as when they come from one mesh or one exporter run. The
  shared face then joins the two meshes. If the facets differ, Omphys cannot
  tell; Gmsh may fail or mesh the solids apart.
- **Curved surfaces are faceted.** Mesh nodes lie on the facets; a cylinder is
  a prism with as many sides as the STL has, or a little less smooth, since
  mesh faces may cut across facet edges. Planar faces are exact. Export the
  STL fine enough for the accuracy you need, and compare the reported volume
  with the real one.
- **Repairs.** Facets turned inside out are fine (they are reoriented), as are
  facets collapsed to a line (dropped). Holes, self-intersections, repeated or
  non-manifold facets must be repaired in a mesh tool (MeshLab, Gmsh, the
  slicer or CAD program that wrote the file) before the run.
- Cavities inside a solid and conditions on faces between solids are not
  supported yet.
