# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI Compat Package Init
"""Package re-exports for registry and test compatibility.

``registry.py`` imports ``router`` from this package via LazyRouter.
Test fixtures access state dicts (_birth_dates, _session_outcomes,
_user_patterns, _chat_history, _config) for state reset and
``_optimal_activities`` for monkeypatching.
"""

from __future__ import annotations

# Re-export router (used by LazyRouter in registry.py).
from .routes import router

# Re-export state variables (used by test fixtures for state reset).
from .state import (
    _birth_dates,
    _chat_history,
    _config,
    _optimal_activities,
    _session_outcomes,
    _user_patterns,
)

__all__ = [
    "router",
    "_birth_dates",
    "_session_outcomes",
    "_user_patterns",
    "_chat_history",
    "_config",
    "_optimal_activities",
]
