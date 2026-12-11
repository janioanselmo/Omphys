"""The GUI's logic without a toolkit: document, outline, forms, validation and runs (ADR 0036 §2).

Nothing here imports Qt, PyVista or VTK (an import-linter contract), so a trame or notebook
front can reuse it and the normal unit job tests it.
"""
