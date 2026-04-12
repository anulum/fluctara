# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat Package Init
"""Package re-exports for registry and test compatibility.

``registry.py`` imports ``router`` from this package via LazyRouter.
Test fixtures access ``_user_data`` for state reset and
``_assess_risk`` for direct helper assertions.
"""

from __future__ import annotations

# Re-export router (used by LazyRouter in registry.py).
from .routes import router

# Re-export state variables and helpers (used by test fixtures).
from .state import _assess_risk, _user_data

__all__ = [
    "router",
    "_user_data",
    "_assess_risk",
]
