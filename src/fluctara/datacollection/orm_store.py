# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Data Collection Store
"""ORM-backed data collection store — consents, data points, outcomes, reports, GDPR erasure."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMDataCollectionStore(PersistentEngineMixin):
    """Persistent data collection store: consents, data points, outcomes, self-reports."""

    _engine_name = "datacollection"
    _seal_at_rest = True
    _account_namespace = 5526092

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the store with an optional SQLAlchemy session."""
        self._init_persistent(db)

    def record_consent(
        self, user_id: str, study_id: str, scope: str = "full", version: str = "1.0"
    ) -> dict[str, Any]:
        """Record an active study-scoped consent for ``user_id``."""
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

    def revoke_consent(self, consent_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        """Revoke a consent record by ID, scoped to ``user_id`` when provided."""
        c = (
            self._load_owned("consent", consent_id, user_id)
            if user_id is not None
            else self._load("consent", consent_id)
        )
        if not c:
            return None
        c["granted"] = False
        c["revoked_at"] = datetime.now(UTC).isoformat()
        self._store("consent", consent_id, c)
        return c

    def list_consents(self, user_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """List consent records, optionally filtered by ``user_id``."""
        return self._list_entities("consent", user_id=user_id, limit=limit)

    def store_data_point(
        self, user_id: str, metric: str, value: float, tags: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Persist a single telemetry data point owned by ``user_id``."""
        dpid = uuid.uuid4().hex[:16]
        data = {
            "data_point_id": dpid,
            "user_id": user_id,
            "metric": metric,
            "value": value,
            "tags": dict(tags) if tags else {},
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("data_point", dpid, data, user_id=user_id)
        return data

    def list_data_points(self, user_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """List up to ``limit`` telemetry data points owned by ``user_id``."""
        return self._list_entities("data_point", user_id=user_id, limit=limit)

    def delete_data_point(self, data_point_id: str, user_id: str | None = None) -> bool:
        """Delete a telemetry data point by ID, scoped to ``user_id`` when provided."""
        if user_id is not None:
            return self._delete_owned("data_point", data_point_id, user_id)
        return self._delete("data_point", data_point_id)

    def grant_consent(self, user_id: str, purpose: str, ip_address: str = "") -> dict[str, Any]:
        """Record an active purpose-bound consent grant for ``user_id``."""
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
        """Revoke every active consent of ``user_id`` matching ``purpose``.

        Revoking all matching rows (rather than stopping at the first) guarantees
        that :meth:`has_consent` becomes ``False`` even when the purpose was
        granted multiple times.
        """
        consents = self._list_entities("consent", user_id=user_id, limit=None)
        now = datetime.now(UTC).isoformat()
        revoked_any = False
        for c in consents:
            if c.get("purpose") == purpose and c.get("granted"):
                c["granted"] = False
                c["revoked_at"] = now
                self._store("consent", str(c["consent_id"]), c, user_id=user_id)
                revoked_any = True
        return revoked_any

    def get_consents(self, user_id: str) -> list[dict[str, Any]]:
        """Return all consent records owned by ``user_id`` without a silent cap."""
        return self._list_entities("consent", user_id=user_id, limit=None)

    def has_consent(self, user_id: str, purpose: str) -> bool:
        """Return ``True`` when ``user_id`` holds any active consent for ``purpose``."""
        consents = self._list_entities("consent", user_id=user_id, limit=None)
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
        """Record a session outcome with optional biometric summary for ``user_id``."""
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
        The reservation waits for an outcome that is being recorded, so none is missed.
        """
        self.reserve_account(user_id)
        changed = 0
        for record in self._list_entities("outcome", user_id=user_id, limit=None):
            if record.get("biometrics"):
                record["biometrics"] = {}
                self._store("outcome", str(record["outcome_id"]), record, user_id=user_id)
                changed += 1
        self._commit()
        return changed

    def get_outcomes(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return up to ``limit`` session outcomes owned by ``user_id``."""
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
        """Persist a subjective self-report owned by ``user_id``."""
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
        """Return up to ``limit`` self-reports owned by ``user_id``."""
        return self._list_entities("report", user_id=user_id, limit=limit)

    def export_user_data(self, user_id: str, fmt: str = "json") -> dict[str, Any]:
        """Export every consent, outcome, report, and data point owned by ``user_id``."""
        return {
            "user_id": user_id,
            "format": fmt,
            "consents": self._list_entities("consent", user_id=user_id, limit=None),
            "outcomes": self._list_entities("outcome", user_id=user_id, limit=None),
            "reports": self._list_entities("report", user_id=user_id, limit=None),
            "data_points": self._list_entities("data_point", user_id=user_id, limit=None),
        }

    def delete_user_data(self, user_id: str) -> dict[str, Any]:
        """Erase every consent, data point, outcome, and report owned by ``user_id``."""
        entity_specs = (
            ("consent", "consent_id"),
            ("data_point", "data_point_id"),
            ("outcome", "outcome_id"),
            ("report", "report_id"),
        )
        for entity_type, id_key in entity_specs:
            for record in self._list_entities(entity_type, user_id=user_id, limit=None):
                self._delete_owned(entity_type, str(record[id_key]), user_id)
        return {"deleted": True, "user_id": user_id}


def forget_outcome_biometrics(user_id: str, db: Session) -> int:
    """Empty the readings of ``user_id``'s recorded data-collection outcomes; returns how many."""
    return ORMDataCollectionStore(db).forget_outcome_biometrics(user_id)
