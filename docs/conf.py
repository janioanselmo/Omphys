"""Sphinx configuration for omphys."""

import sys
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "_ext"))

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
    "official_site",  # docs/_ext: the home page and the other official pages
]

# index.html is the official home page (docs/_templates/site/home.html), so the contents of
# the documentation are at documentation.html.
root_doc = "documentation"
templates_path = ["_templates"]

source_suffix = {".md": "markdown", ".rst": "restructuredtext"}
myst_enable_extensions = ["colon_fence", "dollarmath", "amsmath", "deflist"]
myst_heading_anchors = 4
myst_fence_as_directive = ["mermaid"]

napoleon_google_docstring = False
napoleon_numpy_docstring = True
autodoc_typehints = "description"
autodoc_member_order = "bysource"

exclude_patterns = ["_build", "showcase"]
html_theme = "furo"
html_baseurl = "https://janioanselmo.github.io/Omphys/"
html_logo = "../gui/src/omphys_gui/icons/omphys.svg"
html_favicon = "../gui/src/omphys_gui/icons/omphys.ico"
html_static_path = ["_static"]
html_css_files = ["omphys.css"]
html_js_files = [("moved.js", {"defer": "defer"})]
html_title = f"Omphys {release}"
