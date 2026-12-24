# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings left by the retired multi-person rooms
"""What remains of the retired ``/api/v2/multiperson`` rooms: their stored readings.

The routes were retired on 2026-11-22; their features live in
``/api/v1/sessions/group`` and ``/ws/group``. Rooms they stored may still hold a
participant's biometric readings (heart rate, HRV, breathing, EEG bands, skin), shown
to every member of the room, so withdrawing ``PUR-BIOMETRIC`` still clears them here.
Nothing creates such rooms any more.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class _RetiredMultipersonRooms(PersistentEngineMixin):
    """The rooms the retired surface stored, under its engine name."""

    _engine_name = "multiperson_compat"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Open the sealed room records under the retired engine name."""
        self._init_persistent(db)


def forget_multiperson_biometrics(user_id: str, db: Session) -> int:
    """Clear ``user_id``'s readings in every stored room; returns how many rooms held some.

    Other members could read those readings, so every room is scanned, not only the rooms
    the account led. Membership, names and roles stay: they are not readings.
    """
    store = _RetiredMultipersonRooms(db)
    cleared = 0

    def _clear(room: dict[str, Any]) -> dict[str, Any] | None:
        """Clear only this member’s readings and skip the write if none remain."""
        participant = room.get("participants", {}).get(user_id)
        if participant is None or participant.get("biometrics") is None:
            return None
        participant["biometrics"] = None
        return room

    for room in store._list_entities("room", limit=None):
        if store._mutate("room", str(room["room_id"]), _clear) is not None:
            cleared += 1
    return cleared
