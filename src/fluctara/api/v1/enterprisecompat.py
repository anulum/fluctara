# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Enterprise Standalone Compatibility
"""Return the standalone status envelope for GET /api/v3/enterprise/status.

The response is static. It does not query an organisation registry, a
provider directory or an EHR system. The contract tests cover keys, value
types and the status code. This endpoint provides no telehealth, analytics
or compliance services.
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
