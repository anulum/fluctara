# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath pacer decision boundaries
"""Keep each pacer window within one biometric decision across workers."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from fluctara.api.v1.privacy import biometric_choice_refusal_reason, get_rights_store
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, notice_version_for
from fluctara.privacy.score_retention import score_write


class PacerChoiceRequired(HTTPException):
    """A rejected beat window, shared by REST and native socket handlers."""

    def __init__(self, reason: str) -> None:
        """Preserve the refusal reason for sockets and the full REST choice response."""
        self.reason = reason
        super().__init__(
            403,
            detail={
                "code": "privacy_choice_required",
                "purpose": "PUR-BIOMETRIC",
                "reason": reason,
                "notice_version": notice_version_for("PUR-BIOMETRIC"),
                "registry_version": PURPOSE_REGISTRY_VERSION,
            },
        )


@contextmanager
def pacer_choice(
    owner: str, align: Callable[[int | None], None], *, scoring: bool = False
) -> Iterator[None]:
    """Discard stale samples before access and reject decisions overtaking scoring.

    The local lock also orders reads with withdrawal callbacks. Never hold a
    database writer lock while processing beats or cross an await in this block.
    """
    with score_write(owner, False):
        rights = get_rights_store()
        sequence = rights.latest_grant_sequence(owner, "PUR-BIOMETRIC")
        refusal = biometric_choice_refusal_reason(owner)
        align(sequence if refusal is None else None)
        if scoring and refusal is not None:
            raise PacerChoiceRequired(refusal)
        yield
        if scoring:
            refusal = biometric_choice_refusal_reason(owner)
            current = rights.latest_grant_sequence(owner, "PUR-BIOMETRIC")
            if refusal is not None or current != sequence:
                align(None)
                raise PacerChoiceRequired(refusal or "choice_changed")
