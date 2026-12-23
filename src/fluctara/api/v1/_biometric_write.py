# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometric write admission
"""Keep a protected write within one uninterrupted period of consent."""

from collections.abc import Callable

from fastapi import HTTPException

from fluctara.api.v1.privacy import get_rights_store
from fluctara.privacy.admissions import choice_admissions
from fluctara.privacy.registry import notice_version_for
from fluctara.privacy.rights import ProcessingGate


def reserve_biometric_write(user_id: str, reserve: Callable[[], None]) -> None:
    """Check the caller before waiting for a destination and again under reservation.

    Parameters
    ----------
    user_id : str
        Authenticated account that owns the data.
    reserve : Callable[[], None]
        Take the same reservation as erasure. Hold it through commit or rollback.

    Raises
    ------
    HTTPException
        Collection is refused or a denial interrupted the submitted operation.
    """
    gate = ProcessingGate(get_rights_store())
    version = notice_version_for("PUR-BIOMETRIC")
    admitted = choice_admissions.admit(user_id, "PUR-BIOMETRIC")
    decision, before = gate.biometric_write(user_id, version)
    if decision.allowed and admitted:
        reserve()
        decision, after = gate.biometric_write(user_id, version)
        if decision.allowed and before == after:
            return
    raise HTTPException(
        403,
        detail={
            "code": "privacy_choice_required",
            "purpose": decision.purpose_id,
            "reason": "choice_changed" if decision.allowed else decision.reason,
            "registry_version": decision.registry_version,
            "notice_version": version,
        },
    )
