# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body Atlas
"""REST endpoints for the legacy body-atlas path."""

from __future__ import annotations

from fastapi import APIRouter

from fluctara.api.v1.atlas import (
    active_meridian,
    catalogue,
    get_chakra,
    get_meridian,
    list_acupoints,
    list_chakras,
    list_meridians,
    scpn_to_chakra,
)

__all__ = [
    "active_meridian",
    "get_chakra",
    "get_meridian",
    "list_acupoints",
    "list_chakras",
    "list_meridians",
    "router",
    "scpn_to_chakra",
]

router = APIRouter(prefix="/api/v1/body-atlas", tags=["body-atlas"])
router.include_router(catalogue)
