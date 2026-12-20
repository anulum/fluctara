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
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, datetime
from itertools import islice
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.contracts.self_tracking_study import adverse_severity_label
from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.research.export import ExportResult, ResearchExporter
from fluctara.research.summary import summarise_metric

#: The columns of a study export, in order: every data point carries exactly these keys.
EXPORT_FIELDS = ("datapoint_id", "study_id", "participant_id", "metric", "value", "recorded_at")


class ORMResearchStore(PersistentEngineMixin):
    """Persistent research store: studies, participants, protocols, publications."""

    _engine_name = "research"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None):
        """Bind the store to ``db``, or keep records in memory without one."""
        self._init_persistent(db)

    def _matching_records(
        self,
        entity_type: str,
        user_id: str | None,
        limit: int | None,
        **criteria: str | None,
    ) -> list[dict[str, Any]]:
        """Take the newest matching records, applying ownership before decoding.

        Study, metric and other attributes can be sealed. Stream the owned payloads
        in batches until the requested number of matches is available. A missing
        limit selects every match for statistics and exports.
        """
        filters = {key: value for key, value in criteria.items() if value is not None}

        def collect(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
            """Stop reading as soon as the page is full."""
            matches = (
                record
                for record in records
                if all(record.get(key) == value for key, value in filters.items())
            )
            return list(islice(matches, limit))

        if self._db is None:
            prefix = f"{entity_type}:"
            return collect(
                self._mem[key]
                for key in reversed(self._mem)
                if key.startswith(prefix)
                and (user_id is None or self._mem_owner.get(key) == user_id)
            )

        query = select(GenericStore.data_json).where(
            GenericStore.engine == self._engine_name,
            GenericStore.entity_type == entity_type,
        )
        if user_id is not None:
            query = query.where(GenericStore.user_id == user_id)
        query = query.order_by(GenericStore.created_at.desc(), GenericStore.id.desc())
        if not filters:
            query = query.limit(limit)
        with closing(self._db.scalars(query.execution_options(yield_per=128))) as rows:
            return collect(self._decode_payload(payload) for payload in rows)

    def create_study(
        self,
        title: str,
        description: str = "",
        owner_id: str = "",
        pi_id: str = "",
        institution_id: str = "",
        *,
        template_id: str | None = None,
        target_enrollment: int = 0,
    ) -> dict[str, Any]:
        """Save template and target with a draft, unowned if ``owner_id`` is empty."""
        sid = uuid.uuid4().hex[:16]
        data = {
            "study_id": sid,
            "title": title,
            "description": description,
            "owner_id": owner_id,
            "pi_id": pi_id,
            "institution_id": institution_id,
            "template_id": template_id,
            "target_enrollment": target_enrollment,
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

    def list_studies(
        self, user_id: str | None = None, limit: int = 50, *, status: str | None = None
    ) -> list[dict[str, Any]]:
        """Return the newest studies matching the optional owner and status."""
        return self._matching_records("study", user_id, limit, status=status or None)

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
        self, user_id: str | None = None, limit: int = 100, *, study_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return the newest registrations matching the optional owner and study."""
        return self._matching_records("participant", user_id, limit, study_id=study_id)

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
        return self._matching_records("institution", None, 100)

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
        """Return up to 200 researchers after applying the institution filter."""
        return self._matching_records(
            "researcher", None, 200, institution_id=institution_id or None
        )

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
        *,
        expiry_date: str | None = None,
    ) -> dict[str, Any]:
        """Replace the study's IRB record, preserving the expiry date when supplied."""
        key = f"irb_{study_id}"
        data = {
            "study_id": study_id,
            "protocol_number": protocol_number,
            "approved_date": approved_date,
        }
        if expiry_date is not None:
            data["expiry_date"] = expiry_date
        self._store("irb", key, data, user_id=user_id)
        return data

    def get_irb(self, study_id: str, *, user_id: str) -> dict[str, Any] | None:
        """Load the owner's stored approval without inventing dates for historical records."""
        return self._load_owned("irb", f"irb_{study_id}", user_id)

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
        """Record an adverse event, owned by ``user_id`` when given.

        Parameters
        ----------
        participant_id : str
            Participant associated with the adverse event.
        description : str
            Human-readable description of the record.
        severity : str
            Severity assigned to the adverse event.
        study_id : str
            Study to which the adverse event belongs.
        user_id : str | None
            Account identifier used to scope the operation.

        Returns
        -------
        dict[str, Any]
            Recorded adverse event for the participant.

        Notes
        -----
        ``ValueError`` — If ``severity`` is not an ``AdverseSeverity`` label; nothing is
        stored.
        """
        label = adverse_severity_label(severity)
        eid = uuid.uuid4().hex[:16]
        data = {
            "event_id": eid,
            "participant_id": participant_id,
            "study_id": study_id,
            "description": description,
            "severity": label,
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
        *,
        quality_score: float = 1.0,
    ) -> dict[str, Any]:
        """Record a metric and quality from zero to one. Study and participant are unchecked."""
        if not 0.0 <= quality_score <= 1.0:
            raise ValueError("quality_score must be between 0 and 1")
        did = uuid.uuid4().hex[:16]
        data = {
            "datapoint_id": did,
            "study_id": study_id,
            "participant_id": participant_id,
            "metric": metric,
            "value": value,
            "quality_score": quality_score,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("datapoint", did, data, user_id=user_id)
        return data

    def get_study_data(
        self, study_id: str, metric: str | None = None, user_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return up to 500 points for the selected owner, study and optional metric."""
        return self._matching_records(
            "datapoint", user_id, 500, study_id=study_id, metric=metric or None
        )

    def _records_of_study(
        self, entity_type: str, study_id: str, user_id: str | None
    ) -> list[dict[str, Any]]:
        """Return every stored ``entity_type`` record of ``study_id``, ``user_id``'s when given.

        Unbounded: a statistic or an export over a capped sample would silently drop rows.
        """
        return self._matching_records(entity_type, user_id, None, study_id=study_id)

    def get_study_statistics(self, study_id: str, user_id: str | None = None) -> dict[str, Any]:
        """Return a study's participant, adverse-event and data-point counts and metric summaries.

        Every stored record of the study counts, only ``user_id``'s when given. A participant is
        enrolled until withdrawn. Each metric is summarised by
        :func:`~fluctara.research.summary.summarise_metric` (count, distinct participants, mean,
        sample standard deviation, minimum, maximum), as
        :class:`~fluctara.research.suite.ResearchSuite` does.
        """
        participants = self._records_of_study("participant", study_id, user_id)
        withdrawn = sum(1 for p in participants if p.get("status") == "withdrawn")
        datapoints = self._records_of_study("datapoint", study_id, user_id)
        values: dict[str, list[float]] = {}
        people: dict[str, set[str]] = {}
        for dp in datapoints:
            metric = str(dp["metric"])
            values.setdefault(metric, []).append(float(dp["value"]))
            people.setdefault(metric, set()).add(str(dp["participant_id"]))
        return {
            "study_id": study_id,
            "total_participants": len(participants),
            "enrolled": len(participants) - withdrawn,
            "withdrawn": withdrawn,
            "adverse_events": len(self._records_of_study("adverse_event", study_id, user_id)),
            "datapoint_count": len(datapoints),
            "metrics": {m: summarise_metric(v, len(people[m])) for m, v in sorted(values.items())},
        }

    def export_study_data(
        self, study_id: str, format: str = "json", user_id: str | None = None
    ) -> ExportResult:
        """Export every data point of a study, ``user_id``'s when given, oldest first.

        Each record holds exactly :data:`EXPORT_FIELDS`; ``format`` is passed to
        :meth:`ResearchExporter.export` (``json``, ``csv`` or ``hdf5``; the route admits json and
        csv).
        """
        datapoints = self._records_of_study("datapoint", study_id, user_id)
        datapoints.sort(key=lambda d: (str(d["recorded_at"]), str(d["datapoint_id"])))
        records = [{key: d[key] for key in EXPORT_FIELDS} for d in datapoints]
        return ResearchExporter().export(records, fmt=format, study_id=study_id)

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
        """Return up to 200 publications matching the optional owner and study."""
        return self._matching_records("publication", user_id, 200, study_id=study_id or None)

    def list_templates(self) -> list[dict[str, Any]]:
        """Return up to 50 stored templates; none are seeded here."""
        return self._matching_records("template", None, 50)

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        """Return a stored template, or ``None``."""
        return self._load("template", template_id)

    def get_dashboard(self, user_id: str | None = None) -> dict[str, Any]:
        """Count all studies in scope and return the newest 50 in the preview."""
        return {
            "total_studies": self._count_entities("study", user_id=user_id),
            "studies": self.list_studies(user_id=user_id),
        }
