# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Current evidence for qualification claims in tests
"""Give a claim that runs on the real clock evidence that is valid while the test runs.

The published example claim carries evidence with fixed dates, as a real record does. A test
or a disposable server that activates a claim today needs evidence that is current today, or
it ends on the day the example expires. The example itself stays as it is published, and the
refusal of expired evidence has its own tests in ``tests/unit/test_qualification_registry.py``.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any

from fluctara.contracts.qualification import QualificationClaim, QualificationEvidence


def current_claim_request(example: dict[str, Any]) -> dict[str, Any]:
    """Make a fresh draft request for an API that checks expiry against its own clock.

    Parameters
    ----------
    example
        The published create request, including its nested target and evidence.

    Returns
    -------
    dict[str, Any]
        An independent copy with a future claim expiry. Evidence dates stay intact.
    """
    request = deepcopy(example)
    request["expires_at"] = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    return request


def current_evidence(claim: QualificationClaim, now: datetime) -> tuple[QualificationEvidence, ...]:
    """Return the evidence of ``claim`` as observed a day before ``now`` and valid for a year.

    Parameters
    ----------
    claim
        The example claim whose evidence is taken over, except for its two dates.
    now
        The aware instant at which the evidence has to be current.

    Returns
    -------
    tuple[QualificationEvidence, ...]
        New evidence records, validated like any other.
    """
    observed = now - timedelta(days=1)
    dates = {"observed_at": observed, "expires_at": observed + timedelta(days=365)}
    return tuple(
        QualificationEvidence.model_validate(item.model_dump() | dates) for item in claim.evidence
    )
