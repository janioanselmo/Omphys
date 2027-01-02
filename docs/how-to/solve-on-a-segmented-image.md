# Solve on a segmented image

A tomography, a micrograph or a medical scan becomes a model in four steps: segment it (give each pixel
the number of its material), turn the segmentation into a mesh with regions, name the sides by place,
and run. Omphys does not segment or mesh images: it reads the mesh that another program made
([mesh files of other programs](../reference/model-geometry.md#mesh-file-of-another-program)).

There are two ways to make the mesh:

| | One pixel, two triangles | 3D Slicer with Cleaver |
| --- | --- | --- |
| For | 2D images | 3D images |
| Interfaces | steps along the pixels | smooth |
| Volumes of the phases | exactly those of the image | must be checked; a default setting took 30 % of a sphere |
| Needs | the script of a [case in the repository](https://github.com/janioanselmo/Omphys/tree/main/benchmarks/validation/microstructure_conductivity), NumPy and Pillow | [3D Slicer](https://www.slicer.org) and its extension SegmentMesher |

## A 2D image

### 1. Segment

The script wants an image with one label per pixel and one channel: any two or more grey values. When a
threshold separates the materials, this is enough:

```python
import numpy as np
from PIL import Image

grey = np.array(Image.open("micrograph.png").convert("L"))
Image.fromarray(np.where(grey > 128, 255, 0).astype(np.uint8)).save("labels.png")
```

Save labels as PNG. JPEG changes the values next to the edges and makes phases that do not exist.

### 2. Make the mesh

```console
$ python image_to_mesh.py reference/rectangles.png microstructure.vtk
microstructure.vtk: 320000 triangles, 160801 nodes
phase 1: image value 0, 77.82 % of the area
phase 2: image value 1, 22.18 % of the area
$ omphys cad microstructure.vtk
```

Compare the shares with what you know of the material. The mesh has the integer array `phase` on its
cells, with the numbers above, and its unit of length is one pixel. `x` is the column of the pixel and
`y` its row, so **`y` grows downwards in the picture**.

### 3. Name the regions and the sides

```yaml
geometry:
  space: 2d
  regions: [matrix, inclusions]
  boundaries: [left, right, bottom, top]
  source:
    mesh: microstructure.vtk
    unit: um                       # the size of a pixel
    regions: {matrix: "1", inclusions: "2"}
    boundaries:
      left: {line: {x: 0 um}}
      right: {line: {x: 400 um}}
      bottom: {line: {y: 0 um}}
      top: {line: {y: 400 um}}
```

When a pixel is not 1 um (or 1 mm, 1 nm), multiply the points before writing the file, as `compare.py`
of the case does. Joints between phases are [interfaces](../reference/model-physics.md#interfaces-between-regions),
found on the mesh: `interfaces: {joint: {between: [matrix, inclusions]}}`.

### 4. Solve, and judge the result

The rest of the model is that of any geometry. The
[case](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/microstructure_conductivity/model.yaml)
finds the effective conductivity of a periodic cell: a mean gradient plus a periodic fluctuation,
written as a [`pde` physics](../reference/pde.md) with `conservative_source` and
[periodic conditions](../reference/model-physics.md#periodic-conditions). For four published images and
four contrasts it is within 0.31 % of the tensors computed by others.

Two errors add up, and refining the mesh reduces only the first:

- **The mesh.** Split each pixel (`--refine 2`) or raise `discretization.degree`, and compare.
- **The pixels.** The steps of an oblique interface stay whatever the mesh. For two layers at 45 degrees with
  a contrast of 5, the effective conductivity is 2.1 % off with layers of 8 pixels (along a row), 1.0 % with 16, 0.5 % with 32 and
  0.25 % with 64. Take one pixel of each two and compare: the difference is about the error of the
  full image.

**Do not read the flux at one point of a stepped interface.** It grows without limit at the corners of the
pixels as the mesh is refined. Averages and flows converge.

## A 3D image, with 3D Slicer

SegmentMesher offers two meshers. Use **Cleaver** (MIT licence). TetGen, which comes in the same extension,
is AGPL: check that its terms suit your use.

What follows **was run by a script, without the window**, on 26/12/2026 with 3D Slicer 5.12.4 (revision 34645),
SegmentMesher 37a56a4 and Cleaver 2.4, on Windows 11. **The clicks below come from the
[documentation of Slicer](https://slicer.readthedocs.io/en/latest/user_guide/image_segmentation.html), the
[page of the extension](https://github.com/lassoan/SlicerSegmentMesher) and the labels of its panel. We did not try
them, nor a real scan**: the test image is a sphere in a block.

### 1. Segment (in the window, not tested by us)

1. Install SegmentMesher in **View > Extension manager** and restart Slicer.
2. Load the image and cut it to the block you want with the **Crop Volume** module, with isotropic spacing if the
   voxels are not cubes. **Give each side a multiple of 4 voxels** (see below).
3. In **Segment Editor**, make one segment per material, with **Threshold** and the other effects.
4. In **Segment Mesher**, choose the segmentation, the segments, `Cleaver` as **Meshing method** and a new
   output model. Under **Advanced > Cleaver parameters**, set the values of the table below, then **Apply**.
5. Save the model with **File > Save** as `.vtu` or `.vtk`.

### 2. The settings that matter

| Setting | Default | Use | Why (measured) |
| --- | --- | --- | --- |
| Additional command line options | none | `--blend_sigma 0` | The default smooths the image with a width of 1 (in mm, not in voxels). A sphere of radius 3 mm lost about 30 % of its volume, with voxels of 0.25 or 0.125 mm and also in finer meshes. With 0 it lost 1.6 % |
| Background padding | 10 % | 0 | With it, the block has a skin of background, its sides are not flat and a `plane` finds nothing |
| Remove background mesh | on | off | Without padding, the group `0` is a material of yours (below) |
| Sampling rate | 0.2 | 1 | On an image of 46 voxels a side, 0.2 ended in an error and 0.5 gave a mesh of a few cells, with no message |
| Feature scaling | 2 | 0.5, then 0.25 | Size of the cells; smaller is finer |

- **A side that is not a multiple of 4 voxels is squeezed.** Cleaver 2.4 cut 41, 42 and 43 voxels to the length of
  40, and 45 to 47 to that of 44, and moved everything inside in proportion, with no message.
- **The groups may not be the numbers of the segments.** When every voxel is in a segment and there is no
  padding, they count from `0` in the order of the segments; with background, `0` is the background and
  they count from `1`. Compare the volumes to know which is which.
- **Slicer turns `x` and `y` round when it saves.** Its window has the axes to the right, to the front and up (RAS), and its
  files have the first two to the left and to the back (LPS): a block from 0 to 10 mm in the window is from
  −10 to 0 mm in the file. Omphys reads the file as it is. If a plane finds nothing, the message says where the
  mesh begins and ends.

### 3. The same by script

This turns a label map (`.nrrd`, one integer per voxel) into a mesh. Give whole paths: Slicer
starts in a folder of its own.

```python
# labels_to_mesh.py
import sys

import slicer
from SegmentMesher import SegmentMesherLogic

source, target = sys.argv[-2:]
labels = slicer.util.loadLabelVolume(source)
if any(size % 4 for size in labels.GetImageData().GetDimensions()):
    sys.exit("cut the image to a multiple of 4 voxels a side")
segmentation = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentationNode")
slicer.modules.segmentations.logic().ImportLabelmapToSegmentationNode(labels, segmentation)
content = segmentation.GetSegmentation()
segments = [content.GetNthSegmentID(i) for i in range(content.GetNumberOfSegments())]
model = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLModelNode", "mesh")
model.CreateDefaultDisplayNodes()
SegmentMesherLogic().createMeshFromSegmentationCleaver(
    segmentation,
    model,
    segments,
    "--blend_sigma 0",
    removeBackgroundMesh=False,
    paddingRatio=0.0,
    featureScale=0.5,
    samplingRate=1.0,
)
slicer.util.exit(0 if slicer.util.saveNode(model, target) else 1)
```

```console
> Slicer.exe --no-splash --no-main-window --python-script C:\case\labels_to_mesh.py C:\case\labels.nrrd C:\case\mesh.vtu
```

Label 0 of the map is the background and makes no segment. Number the materials from 1.

### 4. Solve in Omphys

```yaml
schema_version: 2
name: ball-in-a-block
geometry:
  space: 3d
  regions: [block, ball]
  boundaries: [hot, cold]
  source:
    mesh: mesh.vtu
    unit: mm                                 # Slicer works in mm
    regions: {block: "0", ball: "1"}         # see "The groups" above
    boundaries:
      hot: {plane: {x: 0 mm}}                # of the file, not of the window
      cold: {plane: {x: 10 mm}}
materials:
  a: {regions: block, properties: {thermal_conductivity: 1 W/(m*K)}}
  b: {regions: ball, properties: {thermal_conductivity: 10 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 310 K}
      - {type: temperature, boundaries: cold, temperature: 300 K}
studies:
  main: {steps: [{type: stationary}]}
output:
  region_integrals:
    volume: {expression: "1", physics: heat}   # m^3 of each region
```

**Compare the volumes with those of the segments** (module **Segment Statistics** in Slicer) before you trust any
result: they show all the problems above. In our test:

| Ball of radius 3 mm in a block of 10 mm, conductivity 10 to 1 | Nodes | Volume of the ball (mm³) | Heat flow for 10 K (W) |
| --- | --- | --- | --- |
| Round, made by Omphys from [shapes](build-a-geometry-from-shapes.md) (curved cells of 1.3 to 0.8 mm) | | 113.1 | 0.1278 to 0.1279 |
| Voxels of the image (0.25 mm) | | 112.6 | |
| Cleaver, no padding, sampling 1, feature scaling 0.5, **default smoothing** | 3006 | 77.5 | 0.1186 (−7 %) |
| the same with `--blend_sigma 0` | 3919 | 108.4 | 0.1267 (−0.9 %) |
| the same, feature scaling 0.25 | 21504 | 110.9 | 0.1274 (−0.3 %) |
