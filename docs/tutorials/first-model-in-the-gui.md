% The pictures are made by first_model_in_the_gui.py, which does these steps in the window.

# First model in the interface

In this tutorial you build a heat conduction model in the
[desktop interface](../how-to/use-the-gui.md), run it and compare the result with a hand
calculation. It is the wall of
[Your first heat conduction simulation](first-heat-simulation.md): stainless steel, 10 cm thick,
one face at 200 °C, the other cooled by air at 20 °C. That page explains each line of the model
file; this one, the window. It takes about 20 minutes.

You draw the geometry, name its faces and add the material, the physics and the study with the
mouse, and type the values in forms. You write no YAML.

## What you need

- The interface, `omphys-gui`, with the heat module `omphys-heat`, and an engine that
  *Run → Engine settings... → Check engine* finds:
  [Install and start](../how-to/use-the-gui.md#install-and-start).
- An empty folder for the model.

Start `omphys-gui`. The first page offers three questions that make a complete model, a new model, the
examples and the models you opened last. Here you build the model yourself: choose **3D**.

```{figure} images/gui-start.png
:alt: The start page: the three questions, a new model in 2D, 2D axisymmetric or 3D, a file, and four examples.

The start page.
```

The window has six steps at the top: *Geometry*, *Materials*, *Physics*, *Mesh*, *Study* and
*Results*. The tree on the left shows the current step, the 3D view is in the middle and the
settings of what you select are on the right. The foot of the window counts what is missing. The
forms appear a few seconds after the window, when the modules have been read.

## 1. Draw the wall

1. In the step *Geometry*, select *untitled*, at the top of the tree, and type `steel_wall` in
   *Name*.
2. Select *Geometry* in the tree. In *Regions*, type `wall` and press Enter: the wall is one
   region.
3. *Add geometry → Add shape → Box*, above the tree. The box fills the region `wall`, and its form opens. In *Size*,
   type `10 cm, 20 cm, 20 cm` and press Enter: the thickness is along x.

The box appears in the middle of the window after a few seconds. Turn it with the left button, zoom with
the wheel. The numbers in the bar of steps say what the model still lacks; that is expected.

## 2. Name the two faces

A condition acts on a named boundary. Only two faces need a name: for heat, a face without a
condition is insulated.

1. Choose *Colour by → Boundaries* above the view.
2. Click one of the two large faces. The window says which side it is and asks for a name: for
   `box.xmin` type `hot_face`, for `box.xmax` type `cooled_face`.
3. Turn the box and name the opposite face, with the other name.

```{figure} images/gui-geometry.png
:alt: The window with the geometry form and the box in the 3D view, its two named faces coloured.

The wall with its two named faces; the one selected is outlined.
```

The list above the form shows the side of each name. If you named another face, press Ctrl+Z.

## 3. Add the material, the physics and the study

What you add comes from the buttons above the tree, which change with the step (*Edit → Add* and a
right-click on the tree offer the same). The form of what you added opens at once, and the first field that must
be filled in has the keyboard. Press Enter after each value.

1. **Mesh.** Open the step *Mesh*. In *Max size*, type `2 cm`.
2. **Material.** In the step *Materials*, *Add material → With its own properties*. It is already in the region `wall`,
   the only one. Press the pencil above the tree (F2) and call it `steel`.
3. **Physics.** In the step *Physics*, *Add physics → Heat transfer*. Its form needs nothing now.
4. **The hot face.** *Condition → Temperature*. In *Boundaries*,
   type `hot_face`, or click that face in the 3D view. In *Temperature*, type
   `200`: the unit box says °C (another unit chosen later converts the number).
5. **The cooled face.** *Condition → Convection*, with
   `cooled_face` in *Boundaries*, `50` in *Heat transfer coefficient*, in `W/(m^2*K)`, and
   `20` in *External temperature*, in °C.
6. **Study.** In the step *Study*, *Add study → Stationary*: a study with one steady step.
7. **The conductivity.** Go back to the step *Materials*, where *steel* is selected. In *Thermal conductivity*, type `14.9`, with the
   unit `W/(m*K)`. Now that the model has a physics, the form lists only the properties it reads.

The count at the foot of the window falls as you go, and is 0 at the end: the model is complete. If
something is still missing, *Go there* leads to it. Save the model with Ctrl+S as
`steel_wall.yaml` in your folder.

```{figure} images/gui-form.png
:alt: The form of the convection condition, with its boundary, heat transfer coefficient and external temperature.

The buttons above the tree, and the form of the convection condition.
```

The model is a text file, and the *YAML* tab shows it. After the geometry it has what you added:

% the rest of the model
```yaml
mesh:
  max_size: 2 cm

materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: 14.9 W/(m*K)

physics:
  heat_transfer:
    type: heat_transfer
    boundary_conditions:
      - type: temperature
        boundaries: hot_face
        temperature: 200 degC
      - type: convection
        boundaries: cooled_face
        heat_transfer_coefficient: 50 W/(m^2*K)
        external_temperature: 20 degC

studies:
  study:
    steps:
      - type: stationary
```

## 4. Make a mistake

In the *YAML* tab, change `50 W/(m^2*K)` to `50 W/m^2`. Within a second, the foot of the window says that
the coefficient has the wrong dimension. Press the count beside it: the *Problems* list says at
which line. The condition is marked in the
tree, and the field in its form.

```{figure} images/gui-problem.png
:alt: The problems panel with the wrong unit of the heat transfer coefficient, marked also in the tree and in the form.

A wrong unit, marked in the list, in the tree and in the form.
```

Double-click the problem to go to it. Press Ctrl+Z to undo the change: the marks go away.

## 5. Run it

Press F5 (*Run → Run model*). The status bar shows the progress, and the log what the engine
says. The first run takes longer, because the equations are compiled.

The window passes to the *Results* step by itself and shows the temperature. The colours change only along x: the
other four faces are insulated.

```{figure} images/gui-results.png
:alt: The temperature of the wall in the results view, from the hot face to the cooled face, with the colour bar in kelvin.

The temperature of the wall.
```

## 6. Compare with the hand calculation

The conduction through the wall and the convection at its face are in series, so the heat flux is

$$
q = \frac{T_0 - T_\infty}{L/k + 1/h} = \frac{200 - 20}{0.1/14.9 + 1/50} = 6738.7\ \text{W/m}^2,
$$

and the cooled face is at

$$
T(L) = T_\infty + \frac{q}{h} = 20 + \frac{6738.7}{50} = 154.77\ ^\circ\text{C} = 427.92\ \text{K}.
$$

The colour bar starts at that temperature. In the *Line plot* tab, choose *Along x, through the
middle*: the temperature falls in a straight line from 473.15 K to 427.92 K.

```{figure} images/gui-line.png
:alt: The line plot of the temperature through the wall, a straight line from 473 K to 428 K.

The temperature through the thickness of the wall.
```

## Where to go next

- Change the coefficient in its form and press F5 again.
- [Build a geometry from shapes](../how-to/build-a-geometry-from-shapes.md): holes, copies,
  extrusions.
- [Use the Omphys GUI](../how-to/use-the-gui.md): everything the window does, and its limits.
- [Your first heat conduction simulation](first-heat-simulation.md): the same model file, line
  by line, and a transient one.
