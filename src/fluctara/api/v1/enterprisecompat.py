# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Enterprise Standalone Compatibility (Batch E Phase 1)
"""Standalone-compatible /api/v3/enterprise/status gap-fill route.

Closes the single Phase 25 Enterprise & Telehealth route reported
missing by the parity audit: GET /api/v3/enterprise/status. The full
Phase 25 enterprise surface (~13 routes covering organisation /
provider management, telehealth sessions, EHR integration, HIPAA
compliance, analytics dashboard) is the responsibility of a future
`enterprisecompatfull.py` in Phase 2/3 — this module only fills the
audit-reported gap with the standalone status alias.

**Caveats (lead first):**
- Closed-form stub. The route returns a static status envelope; there
  is NO real organisation registry, NO provider directory, NO real
  EHR integration.
- Tests verify SHAPE only (key set, types, status code).
- Full enterprise family (organisation, provider, telehealth, EHR,
  HIPAA compliance) deferred to Phase 2/3.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

router = APIRouter(prefix="/api/v3/enterprise", tags=["enterprise"])


@router.get("/status")
def get_enterprise_status() -> dict[str, Any]:
    """Report that no enterprise surface exists behind this path.

    The answer used to list ``hipaa_compliance``, ``ehr_integration``, ``telehealth`` and
    ``provider_dashboard`` as features, next to zero organisations and zero providers.
    There is no enterprise backend here: no organisation can be created, no provider
    exists, nothing integrates with an EHR and no telehealth session runs. The counts stay
    at zero because they always were; the feature list is gone, and the reason is stated.
    """
    # Contract-locked: the JSON keys `organizations` and `providers` match the
    # standalone /api/v3/enterprise/status response exactly.
    return {
        "name": "Enterprise & Telehealth",
        "status": "not_implemented",
        "organizations": 0,
        "providers": 0,
        "features": [],
        "reason": (
            "No enterprise surface stands behind this path: no organisation or provider "
            "record exists, nothing integrates with an EHR, and no telehealth session runs. "
            "Enterprise accounts, if they are offered, will be built on the platform's own "
            "accounts, membership and billing."
        ),
    }
