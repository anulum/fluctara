# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Retention of learning from session EVS
"""Remove session-derived rewards without relying on a capped history view."""

from __future__ import annotations

from sqlalchemy.orm import Session

from fluctara.db.models import GenericStore
from fluctara.intelligence.arsis import existing_arsis_service
from fluctara.intelligence.persistence import OptimizerOutcomeStore, is_session_reward


def forget_session_learning(user_id: str, db: Session) -> int:
    """Forget the account's sourced scores in the optimiser and ARSIS."""
    from fluctara.api.v1.intelligence import forget_session_optimizer

    store = OptimizerOutcomeStore(db)
    rows = db.query(GenericStore).filter_by(
        engine="intelligence_optimizer", entity_type="outcome", user_id=user_id
    )
    # Scan by primary key rather than offset. A deletion changes offsets and
    # would otherwise skip records. Hold one transaction across all pages.
    page = rows.with_entities(GenericStore.id, GenericStore.data_json).order_by(GenericStore.id)
    removed = 0
    remaining = page
    while batch := remaining.limit(128).with_for_update().all():
        ids = [
            key
            for key, payload in batch
            if is_session_reward(store._decode_payload(payload), user_id)
        ]
        if ids:
            removed += rows.filter(GenericStore.id.in_(ids)).delete(synchronize_session=False)
        remaining = page.filter(GenericStore.id > batch[-1][0])
    db.commit()
    removed += forget_session_optimizer(user_id)
    service = existing_arsis_service()
    if service is not None:
        removed += service.forget_session_scores(user_id)
    return removed
