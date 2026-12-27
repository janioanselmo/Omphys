"""Sphinx configuration for omphys."""

from importlib import metadata

project = "Omphys"
author = "Jânio Anselmo and omphys contributors"
copyright = "2026, Jânio Anselmo and omphys contributors"  # noqa: A001
try:
    release = metadata.version("omphys")
except metadata.PackageNotFoundError:
    release = "0.0.0"
version = release

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.mathjax",
    "sphinx.ext.viewcode",
    "sphinxcontrib.mermaid",
]

source_suffix = {".md": "markdown", ".rst": "restructuredtext"}
myst_enable_extensions = ["colon_fence", "dollarmath", "amsmath", "deflist"]
myst_heading_anchors = 3
myst_fence_as_directive = ["mermaid"]

napoleon_google_docstring = False
napoleon_numpy_docstring = True
autodoc_typehints = "description"
autodoc_member_order = "bysource"

exclude_patterns = ["_build"]
html_theme = "furo"
html_logo = "../gui/src/omphys_gui/icons/omphys.svg"
html_favicon = "../gui/src/omphys_gui/icons/omphys.ico"
html_static_path = ["_static"]
html_css_files = ["omphys.css"]
html_title = f"Omphys {release}"
