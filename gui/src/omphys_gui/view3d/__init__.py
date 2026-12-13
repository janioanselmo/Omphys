"""The 3D view of the GUI (ADR 0036 §2): PyVista and pyvistaqt over the model's preview.

``scene`` draws a :class:`~omphys_gui.model.geometry.Preview` into any PyVista plotter and
picks cells (no Qt); ``widget`` puts it in the main window with the list of names. PyVista and
VTK are imported when a preview is first shown, so the GUI starts (and its forms work) where
they are missing or OpenGL is not available.
"""
