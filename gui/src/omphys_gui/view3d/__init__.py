"""The 3D views of the GUI (ADR 0036 §2): PyVista and pyvistaqt over a preview or a run.

``scene`` draws a :class:`~omphys_gui.model.geometry.Preview` into any PyVista plotter and
picks cells (no Qt); ``widget`` puts it in the main window with the list of names.
``results`` loads and draws the fields of a run (no Qt); ``results_widget`` puts them in the
window. Both views draw in a ``canvas``, which first checks OpenGL. PyVista and VTK are
imported when something is first shown, so the GUI starts (and its forms work) where
they are missing or OpenGL is not available.
"""
