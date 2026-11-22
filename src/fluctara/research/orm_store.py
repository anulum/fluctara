# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Research Store
"""ORM-backed research store — studies, participants, protocols."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMResearchStore(PersistentEngineMixin):
    """Persistent research store: studies, participants, protocols, publications."""

    _engine_name = "research"

    def __init__(self, db: Session | None = None):
        """Bind the store to ``db``, or keep records in memory without one."""
        self._init_persistent(db)

    def create_study(
        self,
        title: str,
        description: str = "",
        owner_id: str = "",
        pi_id: str = "",
        institution_id: str = "",
    ) -> dict[str, Any]:
        """Create a draft study owned by ``owner_id`` (unowned when empty)."""
        sid = uuid.uuid4().hex[:16]
        data = {
            "study_id": sid,
            "title": title,
            "description": description,
            "owner_id": owner_id,
            "pi_id": pi_id,
            "institution_id": institution_id,
            "status": "draft",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("study", sid, data, user_id=owner_id or None)
        return data

    def get_study(self, study_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        """Load a study; scope to ``user_id`` (owner-gated, no oracle) when given."""
        if user_id is not None:
            return self._load_owned("study", study_id, user_id)
        return self._load("study", study_id)

    def list_studies(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """Return up to ``limit`` studies, only ``user_id``'s when given."""
        return self._list_entities("study", user_id=user_id, limit=limit)

    def add_participant(
        self,
        study_id: str,
        user_id: str,
        role: str = "subject",
        owner_id: str | None = None,
        demographic_group: str = "",
    ) -> dict[str, Any]:
        """Enrol a participant into ``study_id``.

        The owning account is ``owner_id`` when supplied (the enrolling
        investigator, distinct from an anonymous subject reference), otherwise
        ``user_id`` — so direct engine callers keep their prior owner while the
        route stamps the authenticated investigator.
        """
        pid = uuid.uuid4().hex[:16]
        owner = owner_id if owner_id is not None else user_id
        data = {
            "participant_id": pid,
            "study_id": study_id,
            "user_id": user_id,
            "role": role,
            "demographic_group": demographic_group,
            "enrolled_at": datetime.now(UTC).isoformat(),
        }
        self._store("participant", pid, data, user_id=owner)
        return data

    def get_participant(
        self, participant_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Load a participant; scope to its owner (no oracle) when ``user_id`` given."""
        if user_id is not None:
            return self._load_owned("participant", participant_id, user_id)
        return self._load("participant", participant_id)

    def list_participants(
        self, user_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Return up to ``limit`` participants, only those ``user_id`` enrolled when given."""
        return self._list_entities("participant", user_id=user_id, limit=limit)

    def create_protocol(
        self, study_id: str, name: str, parameters: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Store a protocol for a study, with no owner."""
        pid = uuid.uuid4().hex[:16]
        data = {
            "protocol_id": pid,
            "study_id": study_id,
            "name": name,
            "parameters": parameters or {},
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("protocol", pid, data)
        return data

    def get_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        """Return a protocol by id, or ``None``."""
        return self._load("protocol", protocol_id)

    def register_institution(
        self, name: str, country: str, irb_name: str = "", irb_contact: str = ""
    ) -> dict[str, Any]:
        """Register an institution, with no owner."""
        iid = uuid.uuid4().hex[:16]
        data = {
            "institution_id": iid,
            "name": name,
            "country": country,
            "irb_name": irb_name,
            "irb_contact": irb_contact,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("institution", iid, data)
        return data

    def list_institutions(self) -> list[dict[str, Any]]:
        """Return up to 100 institutions."""
        return self._list_entities("institution", limit=100)

    def register_researcher(
        self, name: str, email: str, institution_id: str, orcid: str = "", role: str = ""
    ) -> dict[str, Any]:
        """Register a researcher, with no owner and the institution id unchecked."""
        rid = uuid.uuid4().hex[:16]
        data = {
            "researcher_id": rid,
            "name": name,
            "email": email,
            "institution_id": institution_id,
            "orcid": orcid,
            "role": role,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("researcher", rid, data)
        return data

    def list_researchers(self, institution_id: str | None = None) -> list[dict[str, Any]]:
        """Return up to 200 researchers, or those of one institution among them."""
        researchers = self._list_entities("researcher", limit=200)
        if institution_id:
            researchers = [r for r in researchers if r.get("institution_id") == institution_id]
        return researchers

    def advance_status(
        self, study_id: str, new_status: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Set a study's status to any ``new_status`` (no transition rule).

        ``None`` when the study is missing or, with ``user_id``, belongs to another account.
        """
        s = self.get_study(study_id, user_id=user_id)
        if not s:
            return None
        s["status"] = new_status
        s["updated_at"] = datetime.now(UTC).isoformat()
        self._store("study", study_id, s)
        return s

    def set_irb(
        self,
        study_id: str,
        protocol_number: str,
        approved_date: str,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Store the study's IRB approval (one per study, replaced), owned by ``user_id``."""
        key = f"irb_{study_id}"
        data = {
            "study_id": study_id,
            "protocol_number": protocol_number,
            "approved_date": approved_date,
        }
        self._store("irb", key, data, user_id=user_id)
        return data

    def withdraw_participant(
        self, participant_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Mark an owned participant withdrawn; ``None`` for a foreign/missing id."""
        p = self.get_participant(participant_id, user_id=user_id)
        if not p:
            return None
        p["status"] = "withdrawn"
        self._store("participant", participant_id, p)
        return p

    def record_adverse_event(
        self,
        participant_id: str,
        description: str,
        severity: str,
        study_id: str = "",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Record an adverse event with the severity as given, owned by ``user_id`` when given."""
        eid = uuid.uuid4().hex[:16]
        data = {
            "event_id": eid,
            "participant_id": participant_id,
            "study_id": study_id,
            "description": description,
            "severity": severity,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("adverse_event", eid, data, user_id=user_id)
        return data

    def record_datapoint(
        self,
        study_id: str,
        participant_id: str,
        metric: str,
        value: float,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Record a metric value, owned by ``user_id`` if given; study and participant unchecked."""
        did = uuid.uuid4().hex[:16]
        data = {
            "datapoint_id": did,
            "study_id": study_id,
            "participant_id": participant_id,
            "metric": metric,
            "value": value,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("datapoint", did, data, user_id=user_id)
        return data

    def get_study_data(
        self, study_id: str, metric: str | None = None, user_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return a study's data points (of one ``metric`` if given), ``user_id``'s when given.

        Only 500 stored points are looked at — with a database the newest 500 of any study.
        """
        dps = self._list_entities("datapoint", user_id=user_id, limit=500)
        dps = [d for d in dps if d.get("study_id") == study_id]
        if metric:
            dps = [d for d in dps if d.get("metric") == metric]
        return dps

    def get_study_statistics(self, study_id: str) -> dict[str, Any]:
        """Return an empty statistics record; no statistics are computed here yet."""
        return {"study_id": study_id, "statistics": {}}

    def export_study_data(self, study_id: str, format: str = "json") -> dict[str, Any]:
        """Return an empty export record in ``format``; no data is exported here yet."""
        return {"study_id": study_id, "format": format, "data": []}

    def create_publication(
        self,
        study_id: str,
        title: str,
        journal: str = "",
        doi: str = "",
        pmid: str = "",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Record a publication of a study, owned by ``user_id`` when given."""
        pid = uuid.uuid4().hex[:16]
        data = {
            "publication_id": pid,
            "study_id": study_id,
            "title": title,
            "journal": journal,
            "doi": doi,
            "pmid": pmid,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("publication", pid, data, user_id=user_id)
        return data

    def list_publications(
        self, study_id: str | None = None, user_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return up to 200 publications (``user_id``'s when given), or one study's among them."""
        pubs = self._list_entities("publication", user_id=user_id, limit=200)
        if study_id:
            pubs = [p for p in pubs if p.get("study_id") == study_id]
        return pubs

    def list_templates(self) -> list[dict[str, Any]]:
        """Return up to 50 stored templates; none are seeded here."""
        return self._list_entities("template", limit=50)

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        """Return a stored template, or ``None``."""
        return self._load("template", template_id)

    def get_dashboard(self, user_id: str | None = None) -> dict[str, Any]:
        """Return the number and list of studies (``user_id``'s when given)."""
        studies = self.list_studies(user_id=user_id)
        return {"total_studies": len(studies), "studies": studies}
