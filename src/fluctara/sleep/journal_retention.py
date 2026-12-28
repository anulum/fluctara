# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep journal retention
"""Separate personal reports from clock preferences and reusable learning plans."""

from itertools import batched

from sqlalchemy.orm import Session

from fluctara.db.models import GenericStore
from fluctara.sleep.orm_store import ORMSleepStore

_BATCH_SIZE = 32


def forget_sleep_journal(user_id: str, db: Session) -> int:
    """Erase one journal and its morning reports, keeping the plans and clock preferences.

    Parameters
    ----------
    user_id : str
        Account that refused or withdrew biometric consent.
    db : Session
        Request or rights job session shared by the erasure adapters.

    Returns
    -------
    int
        Number of sleep records, dreams and individual morning reports removed.
    """
    store = ORMSleepStore(db)
    store.reserve(user_id)
    owned = db.query(GenericStore).filter_by(engine="sleep", user_id=user_id)
    reports = owned.filter(GenericStore.entity_type.in_(("sleep_session", "dream_session")))
    # No reports are loaded in this session. Delete in bulk without fetching all their keys.
    removed = reports.delete(False)
    plans = owned.filter_by(entity_type="tmr_plan").populate_existing().with_for_update()
    for batch in batched(plans.yield_per(_BATCH_SIZE), _BATCH_SIZE, strict=False):
        for row in batch:
            data = store._decode_payload(row.data_json)
            if logs := data.get("recall_logs"):
                removed += len(logs)
                data["recall_logs"] = []
                row.data_json = store._encode_payload(data)
                row.version += 1
        # Release dirty objects between batches while keeping one atomic transaction.
        db.flush()
    db.commit()
    return removed
