# Fluctara documentation build configuration
# License: GNU AGPL v3 | Commercial licensing available

import os
import sys

sys.path.insert(0, os.path.abspath("../../src"))

project = "Fluctara"
copyright = "1996-2026 Miroslav Sotek"
author = "Miroslav Sotek"
release = "0.2.0"

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.autosummary",
    "sphinx.ext.intersphinx",
    "sphinx.ext.viewcode",
    "sphinx.ext.napoleon",
    "sphinx.ext.mathjax",
    "sphinx.ext.todo",
    "sphinxcontrib.httpdomain",
]

templates_path = ["_templates"]
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

html_theme = "alabaster"
html_theme_options = {
    "description": "Consciousness-grade audio entrainment engine with SCPN physics",
    "github_user": "anulum",
    "github_repo": "fluctara",
    "github_banner": True,
    "fixed_sidebar": True,
    "show_powered_by": False,
}
html_static_path = ["_static"]
html_title = "Fluctara Documentation"

autodoc_member_order = "bysource"
autodoc_typehints = "description"
napoleon_google_docstring = True
napoleon_numpy_docstring = True
napoleon_include_init_with_doc = True

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "numpy": ("https://numpy.org/doc/stable/", None),
    "fastapi": ("https://fastapi.tiangolo.com/", None),
    "sqlalchemy": ("https://docs.sqlalchemy.org/en/20/", None),
}

todo_include_todos = True

# Math rendering
mathjax3_config = {
    "tex": {
        "macros": {
            "R": r"\mathbb{R}",
            "N": r"\mathbb{N}",
            "phase": [r"\theta_{#1}", 1],
            "coupling": [r"K_{#1#2}", 2],
        }
    }
}
