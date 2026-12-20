# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent binding for room writes
"""Bind a room action to the biometric decision that admitted it."""

from collections.abc import Callable

from fastapi import HTTPException

from fluctara.api.v1.privacy import biometric_choice_refusal_reason, get_rights_store
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, notice_version_for

_PURPOSE = "PUR-BIOMETRIC"


class RoomChoiceRequired(HTTPException):
    """Expose the same coded refusal through the REST and group socket handlers."""

    def __init__(self, reason: str) -> None:
        """Keep the subject and the internal decision sequence off the wire."""
        self.reason = reason
        super().__init__(
            status_code=403,
            detail={
                "code": "privacy_choice_required",
                "purpose": _PURPOSE,
                "reason": reason,
                "registry_version": PURPOSE_REGISTRY_VERSION,
                "notice_version": notice_version_for(_PURPOSE),
            },
        )


def bind_room_choice(user_id: str) -> Callable[[], None]:
    """Check admission now and return a check for each versioned room write attempt."""
    store = get_rights_store()
    sequence = store.latest_grant_sequence(user_id, _PURPOSE)

    def verify() -> None:
        """Reject an earlier action even if a new grant follows withdrawal."""
        reason = biometric_choice_refusal_reason(user_id)
        if reason is not None:
            raise RoomChoiceRequired(reason)
        if store.latest_grant_sequence(user_id, _PURPOSE) != sequence:
            raise RoomChoiceRequired("choice_changed")

    verify()
    return verify
