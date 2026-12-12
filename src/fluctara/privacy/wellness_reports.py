# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent and retention for wellness reports
"""Coordinate writes with withdrawal for both wellness stores in this application process."""

from __future__ import annotations

from threading import Lock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

# Keep the gate and commit in one critical section. A write that already
# passed the gate must finish before withdrawal removes the account's rows.
_WRITE_LOCKS = tuple(Lock() for _ in range(64))


def wellness_lock(user_id: str) -> Lock:
    """Return the same bounded lock stripe for both versions of an account's records."""
    return _WRITE_LOCKS[hash(user_id) % len(_WRITE_LOCKS)]


def forget_wellness_reports(user_id: str, db: Session) -> int:
    """Remove this account's compatibility points and persistent series on withdrawal.

    Count each memory point and each persisted entity once. No metric-name filter
    is safe for the mixed v1 series, which accepts arbitrary names and metadata.
    """
    from fluctara.api.v1.wellnessaicompat.state import erase_user_data
    from fluctara.wellnessai.suite import WellnessAI

    with wellness_lock(user_id):
        removed = erase_user_data(user_id)
        return removed + int(WellnessAI(db=db)._delete_owned("timeseries", user_id, user_id))
