# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice twin withdrawal
"""Coordinate access to voice twins and their erasure within an application process."""

from __future__ import annotations

from threading import Lock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

# Keep the choice check and the resulting write together. A withdrawal arriving
# during a write must remove that write before the withdrawal can return.
_TWIN_LOCKS = tuple(Lock() for _ in range(64))


def twin_lock(user_id: str) -> Lock:
    """Select a bounded lock stripe shared by the owner's v1 and v3 operations."""
    return _TWIN_LOCKS[hash(user_id) % len(_TWIN_LOCKS)]


def forget_voice_twins(user_id: str, db: Session) -> int:
    """Delete the owner's persisted twin and all compatibility profiles and learned state.

    Return the number of twins removed across both stores, including zero on repeat.
    """
    from fluctara.voiceai.compat import erase_user_data
    from fluctara.voiceai.suite import VoiceAI

    with twin_lock(user_id):
        profiles = erase_user_data(user_id)
        return profiles + int(VoiceAI(db=db).delete_twin(user_id))
