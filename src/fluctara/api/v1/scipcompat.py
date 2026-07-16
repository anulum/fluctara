# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCIP Standalone Compatibility (Batch D)
"""Standalone-compatible /api/v3/scip/* routes.

Ports the 36 routes exposed by `add_scip_endpoints.py` in the CCW
standalone application — the Standalone Clinical Intelligence Platform.
Patient records, imports (FHIR, documents, genomic, wearables),
provenance, sessions, outcomes, adverse events, recommendations,
cohorts, analytics (RWE, causal, effectiveness), privacy, jobs, quality,
and error catalogue.

**Authorisation (lead first):**
- Every route resolves the caller via `get_current_user_id` and confines
  access to that account's own records. A patient carries its creating
  account's owner column; sessions, outcomes, adverse events, imports,
  cohorts and jobs are reachable only by the account that owns the
  underlying patient (or created the cohort/job). A record belonging to
  another account is reported as `404` — identical to a missing one, so
  no id is a cross-tenant existence oracle.
- `/similar`, `/cohorts` demographics/outcomes and the protocol analytics
  (`causal`, `effectiveness`, `predict`) draw only from the caller's own
  patients and sessions; `/quality/reports/latest` counts only the
  caller's records. There is NO cross-account patient pooling here — the
  standalone origin was single-tenant, so the `created_by`/`member_ids`
  fields describe the caller's own cohort, never a shared population.

**Persistence (lead first):**
- All clinical state lives in the ORM-backed
  :class:`~fluctara.clinical.orm_scip_compat_store.ORMScipCompatStore` and
  survives a process restart. Payloads are sealed at rest with AES-GCM when
  ``FLUCTARA_PHI_ENCRYPTION_KEY`` is configured, and a PHI write fails
  closed in production when it is not (see :mod:`fluctara.db.field_seal`).
- The per-patient access-audit log is hash-chained; the
  ``/privacy/audit/{id}/integrity`` route recomputes the chain and reports
  actual verification, not a constant.
- GDPR delete removes the patient with their sessions and outcomes;
  adverse events (pharmacovigilance), the audit chain and import records
  are deliberately retained.

**Caveats (lead first):**
- NO real FHIR parsing, NO real document parsing, NO real genomic
  analysis. Imports persist metadata records only.
- `/recommend`, `/similar` and `/optimize` still serve fixed placeholder
  values (confidences, similarity scores, expected improvement); deriving
  them honestly from the recorded sessions is the tracked next slice of
  this surface. `/predict` and the causal/effectiveness analytics already
  compute real statistics from recorded data.
- The RWE endpoints remain static stubs.
- Jobs subsystem is synchronous — "submit" immediately "completes" with
  a deterministic result payload based on job_type.
"""

from __future__ import annotations

import hashlib
import math
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from statistics import fmean, stdev
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from scipy import stats as _scipy_stats

from fluctara.api.v1.deps import get_current_user_id
from fluctara.clinical.orm_scip_compat_store import ORMScipCompatStore, verify_audit_chain
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v3/scip", tags=["scip"])


def _engine(db: Session = Depends(get_db)) -> ORMScipCompatStore:
    return ORMScipCompatStore(db=db)


class BiologicalSex(StrEnum):
    MALE = "male"
    FEMALE = "female"
    INTERSEX = "intersex"
    UNKNOWN = "unknown"


class OutcomeTimepoint(StrEnum):
    BASELINE = "baseline"
    PRE_SESSION = "pre_session"
    POST_SESSION = "post_session"
    FOLLOW_UP = "follow_up"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class PatientCreateRequest(BaseModel):
    date_of_birth: datetime | None = None
    biological_sex: str | None = None
    gender_identity: str | None = None
    ethnicity: str | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    baseline_coherence: float | None = None
    dominant_layer_pattern: dict[str, float] | None = None
    mrn: str | None = None
    insurance_id: str | None = None


class PatientUpdateRequest(BaseModel):
    date_of_birth: datetime | None = None
    biological_sex: str | None = None
    gender_identity: str | None = None
    ethnicity: str | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    baseline_coherence: float | None = None
    dominant_layer_pattern: dict[str, float] | None = None
    is_active: bool | None = None


class FHIRImportRequest(BaseModel):
    patient_id: str
    base_url: str
    client_id: str
    client_secret: str | None = None
    authorization_code: str | None = None


class DocumentImportRequest(BaseModel):
    patient_id: str
    document_type: str
    content: str


class GenomicImportRequest(BaseModel):
    patient_id: str
    source: str = "23andme"
    variants: list[dict[str, Any]] = Field(default_factory=list)


class WearableSyncRequest(BaseModel):
    patient_id: str
    source: str
    entries: list[dict[str, Any]]


class SessionRecordRequest(BaseModel):
    patient_id: str
    protocol_type: str
    protocol_version: str | None = None
    pre_session_r_global: float | None = None
    post_session_r_global: float | None = None
    peak_r_global: float | None = None
    duration_minutes: float
    session_date: datetime = Field(default_factory=lambda: datetime.now(UTC))
    beat_frequency_hz: float | None = None
    carrier_frequency_hz: float | None = None
    scpn_layers_targeted: list[int] | None = None
    completed: bool = True
    early_termination_reason: str | None = None


class OutcomeRecordRequest(BaseModel):
    patient_id: str
    session_id: str | None = None
    instrument: str
    total_score: float
    administered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    timepoint: str = "post_session"
    mcid_achieved: bool | None = None
    change_from_baseline: float | None = None


class AdverseEventRecordRequest(BaseModel):
    patient_id: str
    session_id: str | None = None
    event_type: str
    description: str
    severity: str = "mild"
    causality: str = "possible"
    onset_datetime: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_datetime: datetime | None = None
    action_taken: str | None = None
    outcome: str = "unknown"
    reported_by: str | None = None


class CohortCreateRequest(BaseModel):
    name: str
    description: str | None = None
    inclusion_criteria: dict[str, Any]
    exclusion_criteria: dict[str, Any] = Field(default_factory=dict)
    created_by: str | None = None


class CompareCohortsRequest(BaseModel):
    cohort_a: str
    cohort_b: str
    outcome_measure: str


class JobSubmitRequest(BaseModel):
    job_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: float = Field(120.0, ge=0.1, le=900.0)
    max_retries: int = Field(1, ge=0, le=5)


def _now() -> datetime:
    return datetime.now(UTC)


def _now_iso() -> str:
    return _now().isoformat()


def _parse_sex(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return BiologicalSex(value).value
    except ValueError as exc:
        raise HTTPException(
            400,
            {
                "code": "SCIP_BAD_REQUEST",
                "message": "Unsupported biological_sex",
                "detail": {"biological_sex": value},
            },
        ) from exc


def _serialize_patient(patient: dict[str, Any], include_sensitive: bool = False) -> dict[str, Any]:
    serialized = {k: v for k, v in patient.items() if k != "sensitive_fields"}
    if include_sensitive:
        serialized["sensitive_fields"] = patient.get("sensitive_fields", {})
    return serialized


# -----------------------------------------------------------------------------
# Ownership gates — a patient carries its creating account's owner column;
# every other record inherits the owner through its patient. A record owned by
# another account is reported as 404, identical to a missing one, so no id is
# a cross-tenant existence oracle.
# -----------------------------------------------------------------------------


def _require_owned_patient(
    store: ORMScipCompatStore, patient_id: str, user_id: str
) -> dict[str, Any]:
    """Return the caller's patient, or 404 exactly as a missing patient would."""
    patient = store.get_patient(user_id, patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found")
    return patient


def _require_owned_cohort(
    store: ORMScipCompatStore, cohort_id: str, user_id: str
) -> dict[str, Any]:
    """Return the caller's cohort, or 404 exactly as a missing cohort would."""
    cohort = store.get_cohort(user_id, cohort_id)
    if cohort is None:
        raise HTTPException(404, "Cohort not found")
    return cohort


def _require_owned_job(store: ORMScipCompatStore, job_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's job, or 404 exactly as a missing job would."""
    job = store.get_job(user_id, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job


# -----------------------------------------------------------------------------
# Routes — Patients
# -----------------------------------------------------------------------------


@router.post("/patients")
def create_patient(
    request: PatientCreateRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    # A patient record is linked to the creating account; full clinician RBAC
    # (creating records on behalf of others) is tracked as a separate workstream.
    sex = _parse_sex(request.biological_sex)
    patient_id = str(uuid.uuid4())
    sensitive: dict[str, str] = {}
    if request.mrn:
        sensitive["mrn_hash"] = hashlib.sha256(request.mrn.encode()).hexdigest()[:16]
    if request.insurance_id:
        sensitive["insurance_hash"] = hashlib.sha256(request.insurance_id.encode()).hexdigest()[:16]
    patient = {
        "id": patient_id,
        "user_id": user_id,
        "date_of_birth": (
            request.date_of_birth.date().isoformat() if request.date_of_birth else None
        ),
        "biological_sex": sex,
        "gender_identity": request.gender_identity,
        "ethnicity": request.ethnicity,
        "height_cm": request.height_cm,
        "weight_kg": request.weight_kg,
        "baseline_coherence": request.baseline_coherence,
        "dominant_layer_pattern": request.dominant_layer_pattern,
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "is_active": True,
        "sensitive_fields": sensitive,
    }
    store.create_patient(user_id, patient)
    store.append_audit(user_id, patient_id, "write", _now_iso())
    return _serialize_patient(patient)


@router.get("/patients/{patient_id}")
def get_patient(
    patient_id: str,
    include_sensitive: bool = Query(False),
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    patient = store.get_patient(user_id, patient_id)
    if patient is None:
        raise HTTPException(
            404,
            {
                "code": "SCIP_NOT_FOUND",
                "message": "Patient not found",
                "detail": {"patient_id": patient_id},
            },
        )
    store.append_audit(user_id, patient_id, "read", _now_iso())
    return _serialize_patient(patient, include_sensitive=include_sensitive)


@router.put("/patients/{patient_id}")
def update_patient(
    patient_id: str,
    request: PatientUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    not_found = HTTPException(
        404,
        {
            "code": "SCIP_NOT_FOUND",
            "message": "Patient not found",
            "detail": {"patient_id": patient_id},
        },
    )
    if store.get_patient(user_id, patient_id) is None:
        raise not_found
    update_data = request.model_dump(exclude_none=True)
    if "biological_sex" in update_data:
        update_data["biological_sex"] = _parse_sex(update_data["biological_sex"])
    update_data["updated_at"] = _now_iso()
    patient = store.update_patient(user_id, patient_id, update_data)
    if patient is None:
        # The record vanished between the gate and the merge (concurrent GDPR
        # delete) — report it exactly as the gate would have.
        raise not_found
    store.append_audit(user_id, patient_id, "write", _now_iso())
    return _serialize_patient(patient)


@router.get("/patients/{patient_id}/timeline")
def get_patient_timeline(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, patient_id, user_id)
    sessions = store.sessions_for_patient(user_id, patient_id)
    outcomes = store.outcomes_for_patient(user_id, patient_id)
    aes = store.adverse_events_for_patient(user_id, patient_id)
    return {
        "patient_id": patient_id,
        "sessions": sessions,
        "outcomes": outcomes,
        "adverse_events": aes,
        "session_count": len(sessions),
        "outcome_count": len(outcomes),
        "adverse_event_count": len(aes),
    }


# -----------------------------------------------------------------------------
# Routes — Imports
# -----------------------------------------------------------------------------


@router.post("/import/fhir")
def import_fhir(
    request: FHIRImportRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    entry = {
        "import_id": str(uuid.uuid4()),
        "user_id": user_id,
        "type": "fhir",
        "patient_id": request.patient_id,
        "base_url": request.base_url,
        "status": "completed",
        "records_imported": 0,
        "imported_at": _now_iso(),
    }
    store.record_import(user_id, entry)
    return entry


@router.post("/import/document")
def import_document(
    request: DocumentImportRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    entry = {
        "import_id": str(uuid.uuid4()),
        "user_id": user_id,
        "type": "document",
        "patient_id": request.patient_id,
        "document_type": request.document_type,
        "content_length": len(request.content),
        "status": "completed",
        "imported_at": _now_iso(),
    }
    store.record_import(user_id, entry)
    return entry


@router.post("/import/genomic")
def import_genomic(
    request: GenomicImportRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    entry = {
        "import_id": str(uuid.uuid4()),
        "user_id": user_id,
        "type": "genomic",
        "patient_id": request.patient_id,
        "source": request.source,
        "variants_imported": len(request.variants),
        "status": "completed",
        "imported_at": _now_iso(),
    }
    store.record_import(user_id, entry)
    return entry


def _aggregate_wearable(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for entry in entries:
        key = str(entry["measurement_type"])
        bucket = buckets.setdefault(
            key,
            {"count": 0, "sum": 0.0, "min": None, "max": None, "flagged": 0},
        )
        value = float(entry["value"])
        bucket["count"] += 1
        bucket["sum"] += value
        bucket["min"] = value if bucket["min"] is None else min(bucket["min"], value)
        bucket["max"] = value if bucket["max"] is None else max(bucket["max"], value)
        if entry.get("quality_flag"):
            bucket["flagged"] += 1
    return {
        k: {
            "count": b["count"],
            "mean": round(b["sum"] / b["count"], 6) if b["count"] else None,
            "min": b["min"],
            "max": b["max"],
            "flagged": b["flagged"],
        }
        for k, b in buckets.items()
    }


@router.post("/import/wearable/sync")
def import_wearable(
    request: WearableSyncRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    aggregates = _aggregate_wearable(request.entries)
    entry = {
        "import_id": str(uuid.uuid4()),
        "user_id": user_id,
        "type": "wearable",
        "patient_id": request.patient_id,
        "source": request.source,
        "entries_received": len(request.entries),
        "aggregates": aggregates,
        "status": "completed",
        "imported_at": _now_iso(),
    }
    store.record_import(user_id, entry)
    return entry


@router.get("/provenance/{patient_id}")
def get_provenance(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    imports = store.imports_for_patient(user_id, patient_id)
    return {
        "patient_id": patient_id,
        "import_count": len(imports),
        "imports": imports,
    }


# -----------------------------------------------------------------------------
# Routes — Sessions + Outcomes + AEs
# -----------------------------------------------------------------------------


@router.post("/sessions/{session_id}/record")
def record_session(
    session_id: str,
    request: SessionRecordRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, request.patient_id, user_id)
    entry = {
        "session_id": session_id,
        "patient_id": request.patient_id,
        "protocol_type": request.protocol_type,
        "protocol_version": request.protocol_version,
        "duration_minutes": request.duration_minutes,
        "session_date": request.session_date.isoformat(),
        "pre_session_r_global": request.pre_session_r_global,
        "post_session_r_global": request.post_session_r_global,
        "peak_r_global": request.peak_r_global,
        "beat_frequency_hz": request.beat_frequency_hz,
        "carrier_frequency_hz": request.carrier_frequency_hz,
        "scpn_layers_targeted": list(request.scpn_layers_targeted or []),
        "completed": request.completed,
        "early_termination_reason": request.early_termination_reason,
        "recorded_at": _now_iso(),
    }
    store.record_session(user_id, session_id, entry)
    return entry


@router.get("/sessions/{patient_id}/history")
def get_session_history(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, patient_id, user_id)
    sessions = store.sessions_for_patient(user_id, patient_id)
    return {"patient_id": patient_id, "count": len(sessions), "sessions": sessions}


@router.post("/outcomes/record")
def record_outcome(
    request: OutcomeRecordRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, request.patient_id, user_id)
    outcome_id = f"out_{uuid.uuid4().hex[:12]}"
    entry = {
        "outcome_id": outcome_id,
        "patient_id": request.patient_id,
        "session_id": request.session_id,
        "instrument": request.instrument,
        "total_score": request.total_score,
        "administered_at": request.administered_at.isoformat(),
        "timepoint": request.timepoint,
        "mcid_achieved": request.mcid_achieved,
        "change_from_baseline": request.change_from_baseline,
    }
    store.record_outcome(user_id, entry)
    return entry


@router.post("/adverse-events/record")
def record_adverse_event(
    request: AdverseEventRecordRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, request.patient_id, user_id)
    ae_id = f"ae_{uuid.uuid4().hex[:12]}"
    entry = {
        "ae_id": ae_id,
        "patient_id": request.patient_id,
        "session_id": request.session_id,
        "event_type": request.event_type,
        "description": request.description,
        "severity": request.severity,
        "causality": request.causality,
        "onset_datetime": request.onset_datetime.isoformat(),
        "resolved_datetime": (
            request.resolved_datetime.isoformat() if request.resolved_datetime else None
        ),
        "action_taken": request.action_taken,
        "outcome": request.outcome,
        "reported_by": request.reported_by,
    }
    store.record_adverse_event(user_id, entry)
    return entry


# -----------------------------------------------------------------------------
# Routes — Recommendations / predictions
# -----------------------------------------------------------------------------


@router.get("/recommend/{patient_id}")
def get_recommendations(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, patient_id, user_id)
    session_count = len(store.sessions_for_patient(user_id, patient_id))
    return {
        "patient_id": patient_id,
        "recommendations": [
            {"protocol": "alpha_relax", "confidence": 0.82},
            {"protocol": "gamma_40hz", "confidence": 0.74},
            {"protocol": "theta_meditation", "confidence": 0.66},
        ],
        "based_on_sessions": session_count,
    }


@router.get("/predict/{patient_id}/{protocol}")
def predict_outcome(
    patient_id: str,
    protocol: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, patient_id, user_id)
    deltas = store.protocol_deltas(user_id, protocol)
    basis = "protocol_pre_post_mean"
    if len(deltas) < 2:
        # Fall back to the patient's own pre/post history across protocols.
        deltas = [
            float(s["post_session_r_global"]) - float(s["pre_session_r_global"])
            for s in store.sessions_for_patient(user_id, patient_id)
            if s.get("pre_session_r_global") is not None
            and s.get("post_session_r_global") is not None
        ]
        basis = "patient_history_mean"
    base = {"patient_id": patient_id, "protocol": protocol, "sample_size": len(deltas)}
    if len(deltas) < 2:
        return {
            **base,
            "predicted_response": None,
            "confidence_interval": None,
            "basis": "insufficient_data",
        }
    mean, ci = _mean_ci(deltas)
    return {
        **base,
        "predicted_response": round(mean, 4),
        "confidence_interval": [round(ci[0], 4), round(ci[1], 4)],
        "basis": basis,
    }


@router.get("/similar/{patient_id}")
def get_similar_patients(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, patient_id, user_id)
    # Candidates are drawn only from the caller's own patients — never a
    # cross-tenant enumeration of other accounts' patient ids.
    similar = [pid for pid in store.owned_patient_ids(user_id) if pid != patient_id][:5]
    return {
        "patient_id": patient_id,
        "similar_patients": [
            {"patient_id": pid, "similarity": 0.8 - i * 0.05} for i, pid in enumerate(similar)
        ],
    }


# Contract-locked URL: /optimize/{patient_id} matches standalone scipcompat
# routes; the handler function is renamed to British internally.
@router.post("/optimize/{patient_id}")
def optimise_protocol(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, patient_id, user_id)
    return {
        "patient_id": patient_id,
        "optimised_parameters": {
            "beat_frequency_hz": 12.0,
            "carrier_frequency_hz": 432.0,
            "duration_minutes": 25,
            "intensity": 0.75,
        },
        "expected_improvement_percent": 18.5,
    }


# -----------------------------------------------------------------------------
# Routes — Cohorts
# -----------------------------------------------------------------------------


@router.post("/cohorts")
def create_cohort(
    request: CohortCreateRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    cohort_id = f"coh_{uuid.uuid4().hex[:12]}"
    # The stub inclusion rule ("all patients match") is confined to the
    # caller's own patients — a cohort never spans accounts.
    member_ids = sorted(store.owned_patient_ids(user_id))
    cohort = {
        "cohort_id": cohort_id,
        "user_id": user_id,
        "name": request.name,
        "description": request.description,
        "inclusion_criteria": dict(request.inclusion_criteria),
        "exclusion_criteria": dict(request.exclusion_criteria),
        "created_by": request.created_by,
        "created_at": _now_iso(),
        "member_ids": member_ids,
    }
    store.create_cohort(user_id, cohort)
    return cohort


@router.get("/cohorts/{cohort_id}/demographics")
def get_cohort_demographics(
    cohort_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    cohort = _require_owned_cohort(store, cohort_id, user_id)
    # The index holds only still-existing patients, so a deleted member is
    # skipped rather than resolved to None.
    patients = store.patients_by_id(user_id)
    members = [patients[pid] for pid in cohort["member_ids"] if pid in patients]
    sex_counts: dict[str, int] = {}
    for m in members:
        sex = m.get("biological_sex") or "unknown"
        sex_counts[sex] = sex_counts.get(sex, 0) + 1
    return {
        "cohort_id": cohort_id,
        "total_members": len(members),
        "biological_sex_distribution": sex_counts,
    }


@router.get("/cohorts/{cohort_id}/outcomes")
def get_cohort_outcomes(
    cohort_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    cohort = _require_owned_cohort(store, cohort_id, user_id)
    outcomes = store.outcomes_for_members(user_id, cohort["member_ids"])
    return {
        "cohort_id": cohort_id,
        "outcome_count": len(outcomes),
        "outcomes": outcomes,
    }


# -----------------------------------------------------------------------------
# Analytics helpers — real statistics computed from recorded sessions/outcomes,
# not invented constants.
# -----------------------------------------------------------------------------


def _measure_scores(outcomes: list[dict[str, Any]], measure: str) -> list[float]:
    """Recorded outcome scores on a given instrument."""
    return [
        float(o["total_score"])
        for o in outcomes
        if o.get("instrument") == measure and o.get("total_score") is not None
    ]


def _mean_ci(values: list[float]) -> tuple[float, list[float]]:
    """Sample mean and 95% t-confidence interval (interval collapses if n < 2)."""
    n = len(values)
    mean = fmean(values)
    if n < 2:
        return mean, [mean, mean]
    se = stdev(values) / math.sqrt(n)
    half = float(_scipy_stats.t.ppf(0.975, n - 1)) * se
    return mean, [mean - half, mean + half]


# -----------------------------------------------------------------------------
# Routes — Analytics
# -----------------------------------------------------------------------------


@router.post("/analytics/compare")
def compare_cohorts(
    request: CompareCohortsRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    a = _require_owned_cohort(store, request.cohort_a, user_id)
    b = _require_owned_cohort(store, request.cohort_b, user_id)
    a_scores = _measure_scores(
        store.outcomes_for_members(user_id, a["member_ids"]), request.outcome_measure
    )
    b_scores = _measure_scores(
        store.outcomes_for_members(user_id, b["member_ids"]), request.outcome_measure
    )
    base = {
        "cohort_a": request.cohort_a,
        "cohort_b": request.cohort_b,
        "outcome_measure": request.outcome_measure,
        "n_a": len(a_scores),
        "n_b": len(b_scores),
    }
    if len(a_scores) < 2 or len(b_scores) < 2:
        return {
            **base,
            "mean_difference": None,
            "p_value": None,
            "significant": False,
            "note": "insufficient recorded outcomes for this measure",
        }
    _t, p = _scipy_stats.ttest_ind(a_scores, b_scores, equal_var=False)
    return {
        **base,
        "mean_difference": round(fmean(a_scores) - fmean(b_scores), 4),
        "p_value": round(float(p), 4),
        "significant": bool(p < 0.05),
        "test": "welch_t",
    }


@router.get("/analytics/causal/{protocol}")
def causal_analysis(
    protocol: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    deltas = store.protocol_deltas(user_id, protocol)
    if len(deltas) < 2:
        return {
            "protocol": protocol,
            "average_treatment_effect": None,
            "confidence_interval": None,
            "sample_size": len(deltas),
            "method": "within_subject_pre_post",
            "note": "insufficient recorded sessions",
        }
    ate, ci = _mean_ci(deltas)
    return {
        "protocol": protocol,
        "average_treatment_effect": round(ate, 4),
        "confidence_interval": [round(ci[0], 4), round(ci[1], 4)],
        "sample_size": len(deltas),
        "method": "within_subject_pre_post",
    }


@router.get("/analytics/effectiveness/{protocol}")
def effectiveness_analysis(
    protocol: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    deltas = store.protocol_deltas(user_id, protocol)
    if len(deltas) < 2:
        return {
            "protocol": protocol,
            "effectiveness_score": None,
            "sample_size": len(deltas),
            "significant": False,
            "note": "insufficient recorded sessions",
        }
    mean, ci = _mean_ci(deltas)
    _t, p = _scipy_stats.ttest_1samp(deltas, 0.0)
    return {
        "protocol": protocol,
        "effectiveness_score": round(mean, 4),
        "sample_size": len(deltas),
        "confidence_interval": [round(ci[0], 4), round(ci[1], 4)],
        "p_value": round(float(p), 4),
        "significant": bool(p < 0.05 and mean > 0),
    }


@router.get("/analytics/rwe/report/{report_id}")
def rwe_report(
    report_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return {
        "report_id": report_id,
        "title": "Real-world evidence summary",
        "patients_included": 0,
        "generated_at": _now_iso(),
    }


@router.get("/analytics/rwe/history")
def rwe_history(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {"reports": [], "total": 0}


@router.get("/analytics/rwe/{protocol}")
def rwe_protocol(
    protocol: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return {
        "protocol": protocol,
        "rwe_score": 0.71,
        "sample_size": 200,
    }


# -----------------------------------------------------------------------------
# Routes — Privacy
# -----------------------------------------------------------------------------


@router.get("/privacy/export/{patient_id}")
def privacy_export(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    patient = _require_owned_patient(store, patient_id, user_id)
    sessions = store.sessions_for_patient(user_id, patient_id)
    outcomes = store.outcomes_for_patient(user_id, patient_id)
    store.append_audit(user_id, patient_id, "export", _now_iso(), purpose="gdpr_request")
    return {
        "patient_id": patient_id,
        "patient": _serialize_patient(patient),
        "sessions": sessions,
        "outcomes": outcomes,
        "exported_at": _now_iso(),
    }


@router.delete("/privacy/delete/{patient_id}")
def privacy_delete(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    removed = store.delete_patient_cascade(user_id, patient_id)
    if removed is None:
        raise HTTPException(404, "Patient not found")
    sessions_removed, outcomes_removed = removed
    store.append_audit(user_id, patient_id, "delete", _now_iso(), purpose="gdpr_request")
    return {
        "deleted": True,
        "patient_id": patient_id,
        "sessions_removed": sessions_removed,
        "outcomes_removed": outcomes_removed,
    }


@router.get("/privacy/audit/{patient_id}")
def privacy_audit(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, patient_id, user_id)
    entries = store.audit_entries(user_id, patient_id)
    return {
        "patient_id": patient_id,
        "audit_entries": entries,
        "entry_count": len(entries),
    }


@router.get("/privacy/audit/{patient_id}/integrity")
def privacy_audit_integrity(
    patient_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    _require_owned_patient(store, patient_id, user_id)
    entries = store.audit_entries(user_id, patient_id)
    # Real verification: recompute the hash chain over the stored entries.
    intact, head = verify_audit_chain(entries)
    return {
        "patient_id": patient_id,
        "entry_count": len(entries),
        "integrity_hash": head,
        "intact": intact,
    }


# -----------------------------------------------------------------------------
# Routes — Jobs
# -----------------------------------------------------------------------------


@router.post("/jobs/submit")
def submit_job(
    request: JobSubmitRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    # Synchronous stub: job "completes" immediately with a job-type-specific
    # result dict. Real standalone is async.
    result: dict[str, Any]
    if request.job_type == "cohort_analysis":
        result = {"cohort_size": 0, "effect_size": 0.0}
    elif request.job_type == "fhir_bulk_import":
        result = {"records_imported": 0}
    else:
        result = {"note": "generic job result stub"}
    entry = {
        "job_id": job_id,
        "user_id": user_id,
        "job_type": request.job_type,
        "payload": dict(request.payload),
        "status": JobStatus.COMPLETED.value,
        "timeout_seconds": request.timeout_seconds,
        "max_retries": request.max_retries,
        "submitted_at": _now_iso(),
        "completed_at": _now_iso(),
        "result": result,
    }
    store.save_job(user_id, entry)
    return entry


@router.get("/jobs/{job_id}/status")
def job_status(
    job_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    job = _require_owned_job(store, job_id, user_id)
    return {
        "job_id": job_id,
        "job_type": job["job_type"],
        "status": job["status"],
        "submitted_at": job["submitted_at"],
        "completed_at": job.get("completed_at"),
    }


@router.get("/jobs/{job_id}/result")
def job_result(
    job_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    job = _require_owned_job(store, job_id, user_id)
    if job["status"] != JobStatus.COMPLETED.value:
        raise HTTPException(400, "Job not yet completed")
    return {
        "job_id": job_id,
        "result": job["result"],
        "completed_at": job["completed_at"],
    }


# -----------------------------------------------------------------------------
# Routes — Quality + Errors
# -----------------------------------------------------------------------------


@router.get("/quality/reports/latest")
def quality_latest(
    user_id: str = Depends(get_current_user_id),
    store: ORMScipCompatStore = Depends(_engine),
) -> dict[str, Any]:
    # Sessions are recorded only against owned patients and the GDPR cascade
    # removes them with their patient, so the owner-scoped counts equal the
    # per-patient sums the in-memory version computed.
    return {
        "report_id": f"qr_{uuid.uuid4().hex[:10]}",
        "generated_at": _now_iso(),
        "patient_count": store.patient_count(user_id),
        "session_count": store.session_count(user_id),
        "quality_score": 0.92,
        "issues": [],
    }


@router.get("/quality/reports/{report_id}")
def quality_by_id(
    report_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return {
        "report_id": report_id,
        "quality_score": 0.9,
        "issues": [],
        "generated_at": _now_iso(),
    }


@router.get("/errors/catalog")
def errors_catalog(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {
        "errors": [
            {
                "code": "SCIP_NOT_FOUND",
                "http_status": 404,
                "description": "Requested entity does not exist",
            },
            {
                "code": "SCIP_BAD_REQUEST",
                "http_status": 400,
                "description": "Request validation failed",
            },
            {
                "code": "SCIP_FORBIDDEN",
                "http_status": 403,
                "description": "Insufficient privileges for the requested operation",
            },
            {
                "code": "SCIP_CONFLICT",
                "http_status": 409,
                "description": "Resource state prevents the operation",
            },
        ]
    }
