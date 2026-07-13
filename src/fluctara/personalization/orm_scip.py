# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orm Scip
"""ORM-backed SCIP store — persists session outcomes to EntSession model."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import EntSession
from fluctara.personalization.scip import (
    ProtocolRecommendation,
    SCIPRecommender,
    SensitivityProfile,
    SessionOutcome,
)


class ORMSCIPStore:
    """Wraps SCIPRecommender with DB-backed history loading."""

    def __init__(self, db: Session):
        self._db = db
        self._engine = SCIPRecommender()

    def load_history(self, user_id: str) -> int:
        """Load session history from DB into the SCIP recommender. Returns count loaded."""
        rows = (
            self._db.query(EntSession)
            .filter(EntSession.user_id == user_id)
            .order_by(EntSession.created_at.asc())
            .all()
        )
        count = 0
        for row in rows:
            if row.evs_avg is None:
                continue
            outcome = SessionOutcome(
                session_id=row.id,
                protocol_id=row.protocol_id or "unknown",
                evs_avg=row.evs_avg or 0.0,
                evs_peak=row.evs_peak or 0.0,
                duration_min=row.duration_s / 60.0 if row.duration_s else 0.0,
            )
            self._engine.record_outcome(user_id, outcome)
            count += 1
        return count

    def recommend(
        self,
        user_id: str,
        intent: str = "relaxation",
        available_protocols: list[str] | None = None,
    ) -> ProtocolRecommendation:
        self.load_history(user_id)
        return self._engine.recommend(user_id, intent, available_protocols)

    def get_profile(self, user_id: str) -> SensitivityProfile:
        self.load_history(user_id)
        return self._engine.get_profile(user_id)

    def get_learning_curve(self, user_id: str) -> list[dict[str, Any]]:
        self.load_history(user_id)
        return self._engine.get_learning_curve(user_id)
