# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Compat Package Init
"""Package re-exports for registry and test compatibility.

``registry.py`` imports ``router`` from this package.
Test fixtures access ``_sessions``, ``_goals``, ``_insights``,
and ``_calc_streak`` for state reset and direct assertions.
"""

from __future__ import annotations

# Import aliases module so the alias routes register on the shared router.
from . import (
    aliases as _aliases,  # noqa: F401 — side-effect import: registers alias routes on the shared router
)

# Re-export router (used by LazyRouter in registry.py).
from .routes import router

# Re-export state variables (used by test fixtures for state reset).
from .state import _calc_streak, _goals, _insights, _sessions

__all__ = [
    "router",
    "_sessions",
    "_goals",
    "_insights",
    "_calc_streak",
]
