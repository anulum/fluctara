# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Claim Firewall
"""Verify current claim authority before programme candidate assembly."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, cast

from fluctara.claims.policy import ClaimPolicyViolation
from fluctara.contracts.programme_passport import ClaimIntendedUse, ClaimStateReference


class ClaimBuildAuthority(Protocol):
    """Minimal current-receipt authority required by the build gate."""

    def authorise_build(
        self,
        claim_id: str,
        revision: int,
        record_sha256: str,
        integrity_mac: str,
    ) -> object:
        """Verify one exact current product claim receipt."""


def verify_programme_claims(
    references: Sequence[ClaimStateReference],
    authority: ClaimBuildAuthority | None,
) -> None:
    """Fail closed when a product-facing claim lacks current authority."""

    for reference in references:
        if reference.intended_use is not ClaimIntendedUse.PRODUCT_CLAIM:
            continue
        if authority is None:
            raise ClaimPolicyViolation("product claim lifecycle authority is unavailable")
        authority.authorise_build(
            reference.claim_id,
            cast(int, reference.claim_lifecycle_revision),
            cast(str, reference.claim_lifecycle_sha256),
            cast(str, reference.claim_lifecycle_mac),
        )


__all__ = ["ClaimBuildAuthority", "verify_programme_claims"]
