# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sphinx Documentation Configuration

import os
import sys

sys.path.insert(0, os.path.abspath("../../src"))

project = "Fluctara"
copyright = "1996-2026 Miroslav Sotek"
author = "Miroslav Sotek"
release = "0.4.0"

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
    "description": "Rust-first SCPN audio engine with biometric feedback and Python",
    "github_user": "anulum",
    "github_repo": "fluctara",
    "github_banner": True,
    "github_button": False,
    "footer_text": "#595959",
    "fixed_sidebar": True,
    "show_powered_by": False,
}
html_static_path = ["_static"]
html_css_files = ["accessibility.css"]
html_js_files = ["accessibility.js"]
html_title = "Fluctara Documentation"

autodoc_member_order = "bysource"
autodoc_typehints = "description"
napoleon_google_docstring = True
napoleon_numpy_docstring = True
napoleon_include_init_with_doc = True
# Autodoc indexes each member. Render NumPy field descriptions inline so
# Napoleon does not register a second target for the same attribute.
napoleon_use_ivar = True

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
