# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Suite
"""Research platform suite: studies, researchers, institutions, participants, publications."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara.contracts.self_tracking_study import adverse_severity_label
from fluctara.research.summary import summarise_metric


class StudyStatus(StrEnum):
    """Stage of a study; moves follow ``VALID_STATUS_TRANSITIONS``."""

    DRAFT = "draft"
    IRB_PENDING = "irb_pending"
    RECRUITING = "recruiting"
    ACTIVE = "active"
    COMPLETED = "completed"
    SUSPENDED = "suspended"


class ExportFormat(StrEnum):
    """A format a study export may name; only JSON carries the data here."""

    CSV = "csv"
    JSON = "json"
    SPSS = "spss"
    STATA = "stata"
    R = "r"
    EXCEL = "excel"


@dataclass
class IRBApproval:
    """An ethics board approval: protocol number and approval and expiry dates as given."""

    irb_id: str
    institution_id: str
    protocol_number: str
    approved_date: str
    expiry_date: str
    status: str = "approved"


@dataclass
class Institution:
    """A research institution and its ethics board contact."""

    institution_id: str
    name: str
    country: str
    irb_name: str = ""
    irb_contact: str = ""
    created_at: str = ""


@dataclass
class Researcher:
    """A researcher at an institution, with an optional ORCID and a role."""

    researcher_id: str
    name: str
    email: str
    institution_id: str
    orcid: str = ""
    role: str = "investigator"
    created_at: str = ""


@dataclass
class Participant:
    """A study participant: enrolment, status, demographic group, adverse events, withdrawal."""

    participant_id: str
    study_id: str
    enrollment_date: str
    status: str = "enrolled"
    demographic_group: str = ""
    adverse_events: list[dict[str, Any]] = field(default_factory=list)
    withdrawn_date: str | None = None


@dataclass
class DataPoint:
    """One recorded metric value of a participant, with a 0–1 quality score."""

    datapoint_id: str
    study_id: str
    participant_id: str
    metric: str
    value: float
    quality_score: float = 1.0
    recorded_at: str = ""


@dataclass
class Publication:
    """A publication of a study: journal, DOI, PMID and status."""

    publication_id: str
    study_id: str
    title: str
    journal: str = ""
    doi: str = ""
    pmid: str = ""
    status: str = "draft"
    submitted_at: str | None = None


@dataclass
class ProtocolTemplate:
    """A study design template: type, default duration and sample size, endpoints."""

    template_id: str
    name: str
    study_type: str
    description: str
    default_duration_weeks: int
    default_sample_size: int
    endpoints: list[str] = field(default_factory=list)


@dataclass
class ResearchStudy:
    """A study: principal investigator, institution, status, template, IRB and target size."""

    study_id: str
    title: str
    principal_investigator_id: str
    institution_id: str
    status: str = "draft"
    protocol_template_id: str | None = None
    irb_approval: dict[str, Any] | None = None
    target_enrollment: int = 0
    created_at: str = ""
    completed_at: str | None = None


_DEFAULT_TEMPLATES = [
    ProtocolTemplate(
        template_id="tpl-focus-rct",
        name="Focus Enhancement RCT",
        study_type="randomized_controlled_trial",
        description="Double-blind RCT measuring entrainment impact on sustained attention",
        default_duration_weeks=8,
        default_sample_size=60,
        endpoints=["attention_score", "evs_avg", "reaction_time_ms"],
    ),
    ProtocolTemplate(
        template_id="tpl-sleep-crossover",
        name="Sleep Quality Crossover",
        study_type="crossover",
        description="2-period crossover comparing delta entrainment vs sham on sleep quality",
        default_duration_weeks=6,
        default_sample_size=40,
        endpoints=["psqi_score", "sleep_onset_latency_min", "total_sleep_time_min"],
    ),
    ProtocolTemplate(
        template_id="tpl-anxiety-single",
        name="Anxiety Reduction Single-Arm",
        study_type="single_arm",
        description="Open-label alpha entrainment for generalized anxiety",
        default_duration_weeks=4,
        default_sample_size=30,
        endpoints=["gad7_score", "hrv_rmssd", "evs_avg"],
    ),
]


VALID_STATUS_TRANSITIONS = {
    "draft": {"irb_pending"},
    "irb_pending": {"recruiting", "draft"},
    "recruiting": {"active", "suspended"},
    "active": {"completed", "suspended"},
    "suspended": {"recruiting", "active"},
}


class ResearchSuite:
    """In-memory research platform: studies, IRB, institutions, participants, publications."""

    def __init__(self) -> None:
        """Start with the built-in templates and no other records."""
        self._studies: dict[str, ResearchStudy] = {}
        self._researchers: dict[str, Researcher] = {}
        self._institutions: dict[str, Institution] = {}
        self._participants: dict[str, Participant] = {}
        self._datapoints: dict[str, DataPoint] = {}
        self._publications: dict[str, Publication] = {}
        self._templates: dict[str, ProtocolTemplate] = {
            t.template_id: t for t in _DEFAULT_TEMPLATES
        }

    # --- Institutions ---

    def register_institution(
        self, name: str, country: str, irb_name: str = "", irb_contact: str = ""
    ) -> Institution:
        """Register an institution and return it."""
        iid = uuid.uuid4().hex[:12]
        inst = Institution(
            institution_id=iid,
            name=name,
            country=country,
            irb_name=irb_name,
            irb_contact=irb_contact,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._institutions[iid] = inst
        return inst

    def list_institutions(self) -> list[dict[str, Any]]:
        """Return every institution."""
        return [asdict(i) for i in self._institutions.values()]

    # --- Researchers ---

    def register_researcher(
        self,
        name: str,
        email: str,
        institution_id: str,
        orcid: str = "",
        role: str = "investigator",
    ) -> Researcher | None:
        """Register a researcher at a known institution; ``None`` for an unknown one."""
        if institution_id not in self._institutions:
            return None
        rid = uuid.uuid4().hex[:12]
        r = Researcher(
            researcher_id=rid,
            name=name,
            email=email,
            institution_id=institution_id,
            orcid=orcid,
            role=role,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._researchers[rid] = r
        return r

    def list_researchers(self, institution_id: str | None = None) -> list[dict[str, Any]]:
        """Return every researcher, or those of one institution."""
        items = list(self._researchers.values())
        if institution_id:
            items = [r for r in items if r.institution_id == institution_id]
        return [asdict(r) for r in items]

    # --- Studies ---

    def create_study(
        self,
        title: str,
        pi_id: str,
        institution_id: str,
        template_id: str | None = None,
        target_enrollment: int = 0,
    ) -> ResearchStudy | None:
        """Create a draft study; ``None`` for an unknown investigator or institution."""
        if pi_id not in self._researchers or institution_id not in self._institutions:
            return None
        sid = uuid.uuid4().hex[:12]
        study = ResearchStudy(
            study_id=sid,
            title=title,
            principal_investigator_id=pi_id,
            institution_id=institution_id,
            protocol_template_id=template_id,
            target_enrollment=target_enrollment,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._studies[sid] = study
        return study

    def get_study(self, study_id: str) -> dict[str, Any] | None:
        """Return a study as a dictionary, or ``None``."""
        s = self._studies.get(study_id)
        return asdict(s) if s else None

    def list_studies(self, status: str | None = None) -> list[dict[str, Any]]:
        """Return every study, or those in ``status``."""
        items = list(self._studies.values())
        if status:
            items = [s for s in items if s.status == status]
        return [asdict(s) for s in items]

    def advance_study_status(self, study_id: str, new_status: str) -> ResearchStudy | None:
        """Move a study to ``new_status`` if the transition table allows it, else ``None``."""
        s = self._studies.get(study_id)
        if not s:
            return None
        allowed = VALID_STATUS_TRANSITIONS.get(s.status, set())
        if new_status not in allowed:
            return None
        s.status = new_status
        if new_status == "completed":
            s.completed_at = datetime.now(UTC).isoformat()
        return s

    def set_irb_approval(
        self, study_id: str, protocol_number: str, approved_date: str, expiry_date: str
    ) -> dict[str, Any] | None:
        """Attach an IRB approval with the dates as given (unchecked); ``None`` for no study."""
        s = self._studies.get(study_id)
        if not s:
            return None
        irb = IRBApproval(
            irb_id=uuid.uuid4().hex[:12],
            institution_id=s.institution_id,
            protocol_number=protocol_number,
            approved_date=approved_date,
            expiry_date=expiry_date,
        )
        s.irb_approval = asdict(irb)
        return s.irb_approval

    # --- Participants ---

    def enroll_participant(self, study_id: str, demographic_group: str = "") -> Participant | None:
        """Enrol a participant into a study, whatever its status; ``None`` for no study."""
        if study_id not in self._studies:
            return None
        pid = uuid.uuid4().hex[:12]
        p = Participant(
            participant_id=pid,
            study_id=study_id,
            enrollment_date=datetime.now(UTC).isoformat(),
            demographic_group=demographic_group,
        )
        self._participants[pid] = p
        return p

    def withdraw_participant(self, participant_id: str) -> Participant | None:
        """Mark a participant withdrawn now; ``None`` when unknown."""
        p = self._participants.get(participant_id)
        if not p:
            return None
        p.status = "withdrawn"
        p.withdrawn_date = datetime.now(UTC).isoformat()
        return p

    def record_adverse_event(
        self, participant_id: str, description: str, severity: str
    ) -> dict[str, Any] | None:
        """Record an adverse event for a participant; ``None`` when unknown.

        Parameters
        ----------
        participant_id : str
            Participant associated with the adverse event.
        description : str
            Human-readable description of the record.
        severity : str
            Severity assigned to the adverse event.

        Returns
        -------
        dict[str, Any] | None
            Recorded event or ``None`` for an unknown participant.

        Notes
        -----
        ``ValueError`` — If ``severity`` is not an ``AdverseSeverity`` label. There is
        no default: an omitted or unknown severity is refused rather than recorded as
        mild.
        """
        label = adverse_severity_label(severity)
        p = self._participants.get(participant_id)
        if not p:
            return None
        event = {
            "event_id": uuid.uuid4().hex[:8],
            "description": description,
            "severity": label,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        p.adverse_events.append(event)
        return event

    def list_participants(self, study_id: str) -> list[dict[str, Any]]:
        """Return the participants of a study."""
        return [asdict(p) for p in self._participants.values() if p.study_id == study_id]

    # --- Data points ---

    def record_datapoint(
        self,
        study_id: str,
        participant_id: str,
        metric: str,
        value: float,
        quality_score: float = 1.0,
    ) -> DataPoint | None:
        """Record a value with its quality clamped to 0–1; ``None`` for an unknown study or person.

        The participant is not checked to belong to the study.
        """
        if study_id not in self._studies or participant_id not in self._participants:
            return None
        did = uuid.uuid4().hex[:12]
        dp = DataPoint(
            datapoint_id=did,
            study_id=study_id,
            participant_id=participant_id,
            metric=metric,
            value=value,
            quality_score=max(0.0, min(1.0, quality_score)),
            recorded_at=datetime.now(UTC).isoformat(),
        )
        self._datapoints[did] = dp
        return dp

    def get_study_data(self, study_id: str, metric: str | None = None) -> list[dict[str, Any]]:
        """Return a study's data points, or those of one metric."""
        items = [d for d in self._datapoints.values() if d.study_id == study_id]
        if metric:
            items = [d for d in items if d.metric == metric]
        return [asdict(d) for d in items]

    # --- Publications ---

    def create_publication(
        self, study_id: str, title: str, journal: str = "", doi: str = "", pmid: str = ""
    ) -> Publication | None:
        """Record a draft publication of a study; ``None`` for no study."""
        if study_id not in self._studies:
            return None
        pid = uuid.uuid4().hex[:12]
        pub = Publication(
            publication_id=pid,
            study_id=study_id,
            title=title,
            journal=journal,
            doi=doi,
            pmid=pmid,
        )
        self._publications[pid] = pub
        return pub

    def list_publications(self, study_id: str | None = None) -> list[dict[str, Any]]:
        """Return every publication, or those of one study."""
        items = list(self._publications.values())
        if study_id:
            items = [p for p in items if p.study_id == study_id]
        return [asdict(p) for p in items]

    # --- Templates ---

    def list_templates(self) -> list[dict[str, Any]]:
        """Return the study design templates."""
        return [asdict(t) for t in self._templates.values()]

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        """Return a template, or ``None``."""
        t = self._templates.get(template_id)
        return asdict(t) if t else None

    # --- Export ---

    def export_study_data(self, study_id: str, fmt: str = "json") -> dict[str, Any]:
        """Return the study and, for JSON only, its data; other formats get a URL nothing serves."""
        data = self.get_study_data(study_id)
        study = self.get_study(study_id)
        return {
            "study": study,
            "format": fmt,
            "record_count": len(data),
            "data": data if fmt == "json" else [],
            "export_url": f"/exports/{study_id}.{fmt}" if fmt != "json" else None,
        }

    # --- Statistics ---

    def get_study_statistics(self, study_id: str) -> dict[str, Any] | None:
        """Return participant and event counts and each metric's summary, or ``None``.

        Each metric is summarised by :func:`~fluctara.research.summary.summarise_metric`, as the ORM
        store behind the routes does.
        """
        if study_id not in self._studies:
            return None
        participants = [p for p in self._participants.values() if p.study_id == study_id]
        datapoints = [d for d in self._datapoints.values() if d.study_id == study_id]
        enrolled = sum(1 for p in participants if p.status == "enrolled")
        withdrawn = sum(1 for p in participants if p.status == "withdrawn")
        adverse = sum(len(p.adverse_events) for p in participants)
        metrics: dict[str, list[float]] = {}
        people: dict[str, set[str]] = {}
        for dp in datapoints:
            metrics.setdefault(dp.metric, []).append(dp.value)
            people.setdefault(dp.metric, set()).add(dp.participant_id)
        metric_summaries = {
            m: summarise_metric(vals, len(people[m])) for m, vals in sorted(metrics.items())
        }
        return {
            "study_id": study_id,
            "total_participants": len(participants),
            "enrolled": enrolled,
            "withdrawn": withdrawn,
            "adverse_events": adverse,
            "datapoint_count": len(datapoints),
            "metrics": metric_summaries,
        }

    def get_dashboard(self) -> dict[str, Any]:
        """Return the totals across every study, researcher, institution and record."""
        return {
            "total_studies": len(self._studies),
            "by_status": {
                s.value: sum(1 for st in self._studies.values() if st.status == s.value)
                for s in StudyStatus
            },
            "total_researchers": len(self._researchers),
            "total_institutions": len(self._institutions),
            "total_participants": len(self._participants),
            "total_datapoints": len(self._datapoints),
            "total_publications": len(self._publications),
        }
