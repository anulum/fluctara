# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat Package Init
"""Package re-exports for registry and test compatibility.

``registry.py`` imports ``router_v2`` and ``router_v3``.
Test fixtures access ``_profiles``, ``_sessions_by_user``,
``_ratings_by_user``, ``_v3_sessions_by_user``, ``_get_profile``, and ``_band_for_hz``.
"""

from __future__ import annotations

# Re-export helpers used in direct test assertions.
from .catalogues import _band_for_hz

# Re-export state variables (used by test fixtures for state reset).
from .state import (
    _get_profile,
    _profiles,
    _ratings_by_user,
    _sessions_by_user,
    _v3_sessions_by_user,
)

# Re-export routers (used by LazyRouter in registry.py).
from .v2_routes import router_v2
from .v3_routes import router_v3

__all__ = [
    "router_v2",
    "router_v3",
    "_profiles",
    "_sessions_by_user",
    "_ratings_by_user",
    "_v3_sessions_by_user",
    "_get_profile",
    "_band_for_hz",
]
