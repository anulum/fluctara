# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed predictive health engine — persists metrics, risks, cohorts, interventions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMPredictiveEngine(PersistentEngineMixin):
    """Predictive engine with persistent storage.

    Stores health metrics, risk profiles, cohorts, and interventions.
    """

    _engine_name = "predictive"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def record_metric(
        self,
        user_id: str,
        metric_type: str,
        value: float,
        source: str = "",
    ) -> dict:
        mid = uuid.uuid4().hex[:16]
        data = {
            "metric_id": mid,
            "user_id": user_id,
            "metric_type": metric_type,
            "value": value,
            "source": source,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("metric", mid, data, user_id=user_id)
        return data

    def get_metrics(self, user_id: str, limit: int = 100) -> list[dict]:
        return self._list_entities("metric", user_id=user_id, limit=limit)

    def set_risk_profile(
        self, user_id: str, overall_risk: str, factors: list[dict] | None = None
    ) -> dict:
        data = {
            "user_id": user_id,
            "overall_risk": overall_risk,
            "factors": factors or [],
            "assessed_at": datetime.now(UTC).isoformat(),
        }
        self._store("risk_profile", user_id, data, user_id=user_id)
        return data

    def get_risk_profile(self, user_id: str) -> dict | None:
        return self._load("risk_profile", user_id)

    def create_intervention(
        self,
        user_id: str,
        name: str,
        description: str = "",
    ) -> dict:
        iid = uuid.uuid4().hex[:16]
        data = {
            "intervention_id": iid,
            "user_id": user_id,
            "name": name,
            "description": description,
            "status": "proposed",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("intervention", iid, data, user_id=user_id)
        return data

    def get_interventions(self, user_id: str) -> list[dict]:
        return self._list_entities("intervention", user_id=user_id)
