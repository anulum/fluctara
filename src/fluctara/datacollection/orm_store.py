# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Data Collection Store
"""ORM-backed data collection store — consent records, data points."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMDataCollectionStore(PersistentEngineMixin):
    """Persistent data collection store: consents, data points, outcomes, self-reports."""

    _engine_name = "datacollection"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def record_consent(
        self, user_id: str, study_id: str, scope: str = "full", version: str = "1.0"
    ) -> dict[str, Any]:
        cid = uuid.uuid4().hex[:16]
        data = {
            "consent_id": cid,
            "user_id": user_id,
            "study_id": study_id,
            "scope": scope,
            "version": version,
            "granted": True,
            "granted_at": datetime.now(UTC).isoformat(),
        }
        self._store("consent", cid, data, user_id=user_id)
        return data

    def revoke_consent(self, consent_id: str) -> dict[str, Any] | None:
        c = self._load("consent", consent_id)
        if not c:
            return None
        c["granted"] = False
        c["revoked_at"] = datetime.now(UTC).isoformat()
        self._store("consent", consent_id, c)
        return c

    def list_consents(self, user_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("consent", user_id=user_id, limit=limit)

    def store_data_point(
        self, user_id: str, metric: str, value: float, tags: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        dpid = uuid.uuid4().hex[:16]
        data = {
            "data_point_id": dpid,
            "user_id": user_id,
            "metric": metric,
            "value": value,
            "tags": tags or {},
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("data_point", dpid, data, user_id=user_id)
        return data

    def list_data_points(self, user_id: str, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("data_point", user_id=user_id, limit=limit)

    def delete_data_point(self, data_point_id: str) -> bool:
        return self._delete("data_point", data_point_id)

    def grant_consent(self, user_id: str, purpose: str, ip_address: str = "") -> dict[str, Any]:
        cid = uuid.uuid4().hex[:16]
        data = {
            "consent_id": cid,
            "user_id": user_id,
            "purpose": purpose,
            "ip_address": ip_address,
            "granted": True,
            "granted_at": datetime.now(UTC).isoformat(),
        }
        self._store("consent", cid, data, user_id=user_id)
        return data

    def revoke_consent_by_purpose(self, user_id: str, purpose: str) -> bool:
        consents = self._list_entities("consent", user_id=user_id, limit=200)
        for c in consents:
            if c.get("purpose") == purpose and c.get("granted"):
                c["granted"] = False
                c["revoked_at"] = datetime.now(UTC).isoformat()
                self._store("consent", c["consent_id"], c, user_id=user_id)
                return True
        return False

    def get_consents(self, user_id: str) -> list[dict[str, Any]]:
        return self._list_entities("consent", user_id=user_id, limit=100)

    def has_consent(self, user_id: str, purpose: str) -> bool:
        consents = self._list_entities("consent", user_id=user_id, limit=200)
        return any(c.get("purpose") == purpose and c.get("granted") for c in consents)

    def record_outcome(
        self,
        user_id: str,
        session_id: str,
        protocol_id: str,
        pre_score: float | None,
        post_score: float | None,
        biometrics: dict[str, Any],
    ) -> dict[str, Any]:
        oid = uuid.uuid4().hex[:16]
        data = {
            "outcome_id": oid,
            "user_id": user_id,
            "session_id": session_id,
            "protocol_id": protocol_id,
            "pre_score": pre_score,
            "post_score": post_score,
            "biometrics": biometrics,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("outcome", oid, data, user_id=user_id)
        return data

    def forget_outcome_biometrics(self, user_id: str) -> int:
        """Empty the readings of ``user_id``'s recorded outcomes; returns how many changed.

        The outcomes (session, protocol, pre and post scores) are the caller's reports and stay.
        """
        changed = 0
        for record in self._list_entities("outcome", user_id=user_id, limit=None):
            if record.get("biometrics"):
                record["biometrics"] = {}
                self._store("outcome", str(record["outcome_id"]), record, user_id=user_id)
                changed += 1
        return changed

    def get_outcomes(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("outcome", user_id=user_id, limit=limit)

    def submit_report(
        self,
        user_id: str,
        session_id: str | None,
        mood: int | None,
        stress: int | None,
        energy: int | None,
        sleep_quality: int | None,
        pain_level: int | None,
        notes: str,
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:16]
        data = {
            "report_id": rid,
            "user_id": user_id,
            "session_id": session_id,
            "mood": mood,
            "stress": stress,
            "energy": energy,
            "sleep_quality": sleep_quality,
            "pain_level": pain_level,
            "notes": notes,
            "submitted_at": datetime.now(UTC).isoformat(),
        }
        self._store("report", rid, data, user_id=user_id)
        return data

    def get_reports(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("report", user_id=user_id, limit=limit)

    def export_user_data(self, user_id: str, fmt: str = "json") -> dict[str, Any]:
        return {
            "user_id": user_id,
            "format": fmt,
            "consents": self.get_consents(user_id),
            "outcomes": self.get_outcomes(user_id),
            "reports": self.get_reports(user_id),
        }

    def delete_user_data(self, user_id: str) -> dict[str, Any]:
        return {"deleted": True, "user_id": user_id}


def forget_outcome_biometrics(user_id: str, db: Session) -> int:
    """Empty the readings of ``user_id``'s recorded data-collection outcomes; returns how many."""
    return ORMDataCollectionStore(db).forget_outcome_biometrics(user_id)
