# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Core Standalone Compatibility (Batch D)
"""Standalone-compatible /api/v3/clinical-core/* routes.

Ports the 10 routes exposed by `add_phase18_20_endpoints.py` in the CCW
standalone application — research studies, consent lifecycle, session
export with format validation, EEG/HRV range checks, and
compliance checklist.

**Caveats (lead first):**
- Data validation is range-check only (no spectral analysis, no true
  artifact detection). EEG validation checks amplitude and sample count;
  HRV checks interval range and duration.
- Consent lifecycle (record, withdraw) is a flag on the stored record, but
  each event now appends a real audit entry (metadata only, never the consent
  text) — see :class:`~fluctara.clinical.orm_core_compat_store.
  ORMClinicalCoreCompatStore`.
- Export returns metadata only, not actual binary/text export.
- Studies and consents persist in the shared store, keyed by ``(creator,
  study_id)`` and owned by their creator, and — because they are PHI — are
  sealed at rest (AES-GCM) when a PHI key is configured. A non-owner reaches
  neither.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from itertools import chain
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.clinical.orm_core_compat_store import ORMClinicalCoreCompatStore
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v3/clinical-core", tags=["clinical-core"])


def _engine(db: Session = Depends(get_db)) -> ORMClinicalCoreCompatStore:
    """Bind the clinical store to the current request's database session."""
    return ORMClinicalCoreCompatStore(db=db)


class ExportFormat(StrEnum):
    """Identify the five format names accepted by the export receipt endpoint."""

    JSON = "json"
    CSV = "csv"
    EDF = "edf"
    BIDS = "bids"
    FHIR = "fhir"


_FORMAT_DESCRIPTIONS: dict[ExportFormat, str] = {
    ExportFormat.JSON: "JSON format - human-readable, universal compatibility",
    ExportFormat.CSV: "CSV format - spreadsheet compatible",
    ExportFormat.EDF: "European Data Format - neurophysiology standard",
    ExportFormat.BIDS: "Brain Imaging Data Structure - neuroimaging research standard",
    ExportFormat.FHIR: "Fast Healthcare Interoperability Resources - healthcare standard",
}


class StudyRequest(BaseModel):
    """Register a caller-selected study ID, investigator, institution and retention settings."""

    study_id: str
    title: str
    principal_investigator: str
    institution: str
    irb_number: str | None = None
    consent_document: str = ""
    consent_version: str = "1.0"
    data_retention_days: int = Field(2555, ge=1, le=36500)
    anonymization_level: str = "pseudonymized"


class ConsentRequest(BaseModel):
    """Supply a study reference, consent version, text and signature type for the caller."""

    study_id: str
    consent_version: str
    consent_text: str
    signature_type: str = "electronic"


class ExportRequest(BaseModel):
    # "validate" shadows BaseModel.validate; use alias to preserve contract.
    """Request a metadata receipt with the supplied session keys and validation preference."""

    model_config = {"populate_by_name": True}

    session_data: dict[str, Any]
    format: str = "json"
    study_id: str | None = None
    validate_data: bool = Field(True, alias="validate")


class ValidateEEGRequest(BaseModel):
    """Provide one sample row per named EEG channel and the sampling rate in Hz."""

    eeg_data: list[list[float]]
    sampling_rate: float = Field(..., gt=0.0, le=8000.0)
    channel_names: list[str]


class ValidateHRVRequest(BaseModel):
    """Provide RR intervals in milliseconds and a minimum total duration in seconds."""

    rr_intervals: list[int]
    min_duration_seconds: int = Field(60, ge=1, le=7200)


# A study id is chosen by the caller, so the registry is keyed by (creator, id):
# two investigators may each register their own "STUDY001" without colliding, and
# no caller can squat another's study id or probe which ids exist across tenants.
# That composite key + owner scoping now lives in the sealed GenericStore via
# ORMClinicalCoreCompatStore; this lock preserves the original module's
# read-modify-write semantics (create-if-absent, consent withdraw) across the
# per-request stores, which do not serialise those on their own.
_LOCK = RLock()


def _now_iso() -> str:
    """Return the current UTC timestamp with its offset."""
    return datetime.now(UTC).isoformat()


def _validate_eeg(
    data: list[list[float]], sampling_rate: float, channels: list[str]
) -> dict[str, Any]:
    """Check channel alignment, duration and peak absolute amplitude across all rows."""
    errors: list[str] = []
    warnings: list[str] = []
    if not data:
        errors.append("EEG data is empty")
        return {"valid": False, "errors": errors, "warnings": warnings, "metrics": {}}
    channel_count = len(data)
    if channel_count != len(channels):
        errors.append(f"Channel count mismatch: {channel_count} data rows vs {len(channels)} names")
    sample_counts = {len(row) for row in data}
    if len(sample_counts) > 1:
        errors.append("Unequal sample counts across channels")
    samples = max(sample_counts) if sample_counts else 0
    duration_sec = samples / sampling_rate if sampling_rate > 0 else 0.0
    if duration_sec < 10:
        errors.append(f"Duration {duration_sec:.1f}s below minimum 10s")
    if sampling_rate < 128:
        warnings.append(f"Sampling rate {sampling_rate} Hz below recommended 256 Hz")
    max_abs = max(map(abs, chain.from_iterable(data)), default=None)
    if max_abs is not None:
        if max_abs > 500:
            errors.append(f"Max amplitude {max_abs:.1f} µV exceeds 500 µV limit")
        if max_abs < 1:
            warnings.append(f"Max amplitude {max_abs:.2f} µV suspiciously low")
    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "channel_count": channel_count,
            "sample_count": samples,
            "duration_seconds": round(duration_sec, 2),
            "sampling_rate": sampling_rate,
        },
    }


def _validate_hrv(rr_intervals: list[int], min_duration: int) -> dict[str, Any]:
    """Measure duration and the fraction of intervals outside the configured range."""
    errors: list[str] = []
    warnings: list[str] = []
    if len(rr_intervals) < 10:
        errors.append(f"Only {len(rr_intervals)} RR intervals; minimum 10 required")
    out_of_range = [rr for rr in rr_intervals if rr < 200 or rr > 2000]
    artifact_percent = (len(out_of_range) / len(rr_intervals) * 100.0) if rr_intervals else 0.0
    if artifact_percent > 20:
        errors.append(f"{artifact_percent:.1f}% artifacts exceeds 20% threshold")
    total_duration_ms = sum(rr_intervals)
    duration_seconds = total_duration_ms / 1000.0
    if duration_seconds < min_duration:
        errors.append(f"Duration {duration_seconds:.1f}s below minimum {min_duration}s")
    if duration_seconds < 300:
        warnings.append("Recommended minimum duration is 300 seconds for HRV analysis")
    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "rr_count": len(rr_intervals),
            "duration_seconds": round(duration_seconds, 2),
            "artifact_percent": round(artifact_percent, 2),
        },
    }


# -----------------------------------------------------------------------------
# Routes — Studies
# -----------------------------------------------------------------------------


@router.post("/studies/create")
def create_study(
    request: StudyRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMClinicalCoreCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Store a study for this account. Reusing an ID on the same account returns 400."""
    with _LOCK:
        if store.get_study(user_id, request.study_id) is not None:
            raise HTTPException(400, "Study already exists")
        store.save_study(
            user_id,
            request.study_id,
            {
                "study_id": request.study_id,
                "title": request.title,
                "principal_investigator": request.principal_investigator,
                "institution": request.institution,
                "irb_number": request.irb_number,
                "consent_document": request.consent_document,
                "consent_version": request.consent_version,
                "data_retention_days": request.data_retention_days,
                "anonymization_level": request.anonymization_level,
                "created_at": _now_iso(),
            },
        )
        store.record_audit("clinicalcore.study.create", user_id, "clinical_study", request.study_id)
    return {"success": True, "study_id": request.study_id}


# -----------------------------------------------------------------------------
# Routes — Consent
# -----------------------------------------------------------------------------


@router.post("/consent/record")
def record_consent(
    request: ConsentRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMClinicalCoreCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Record the caller's consent for a study ID and return its identifier and UTC time."""
    consent_id = f"con_{uuid.uuid4().hex[:12]}"
    consent_date = _now_iso()
    entry = {
        "consent_id": consent_id,
        "user_id": user_id,
        "study_id": request.study_id,
        "consent_version": request.consent_version,
        "consent_text_hash": str(hash(request.consent_text)),
        "signature_type": request.signature_type,
        "consent_date": consent_date,
        "withdrawn": False,
    }
    with _LOCK:
        store.save_consent(user_id, request.study_id, entry)
        store.record_audit("clinicalcore.consent.record", user_id, "clinical_consent", consent_id)
    return {
        "success": True,
        "consent_id": consent_id,
        "consent_date": consent_date,
    }


@router.get("/consent/check/{path_user_id}/{study_id}")
def check_consent(
    path_user_id: str,
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMClinicalCoreCompatStore = Depends(_engine),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever checks their own consent.
    """Check the authenticated account's active consent. The user path segment is ignored."""
    del path_user_id
    with _LOCK:
        consent = store.get_consent(user_id, study_id)
    if consent is None or consent.get("withdrawn"):
        return {"has_consent": False}
    return {
        "has_consent": True,
        "consent_id": consent["consent_id"],
        "consent_date": consent["consent_date"],
        "consent_version": consent["consent_version"],
    }


@router.post("/consent/withdraw/{path_user_id}/{study_id}")
def withdraw_consent(
    path_user_id: str,
    study_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMClinicalCoreCompatStore = Depends(_engine),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever withdraws their own consent.
    """Withdraw the caller's consent. Missing or withdrawn records return success false."""
    del path_user_id
    with _LOCK:
        consent = store.get_consent(user_id, study_id)
        if consent is None or consent.get("withdrawn"):
            return {"success": False, "message": "No active consent found"}
        consent["withdrawn"] = True
        consent["withdrawn_at"] = _now_iso()
        store.save_consent(user_id, study_id, consent)
        store.record_audit(
            "clinicalcore.consent.withdraw", user_id, "clinical_consent", consent["consent_id"]
        )
    return {"success": True, "message": "Consent withdrawn"}


# -----------------------------------------------------------------------------
# Routes — Export
# -----------------------------------------------------------------------------


@router.post("/export")
def export_session_data(
    request: ExportRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return metadata only. The validated flag echoes the request without running checks."""
    try:
        fmt = ExportFormat(request.format.lower())
    except ValueError as exc:
        valid = [f.value for f in ExportFormat]
        raise HTTPException(400, f"Invalid format. Valid formats: {valid}") from exc
    return {
        "user_id": user_id,
        "format": fmt.value,
        "study_id": request.study_id,
        "validated": request.validate_data,
        "session_keys": list(request.session_data.keys()),
        "exported_at": _now_iso(),
    }


@router.get("/export/formats")
def get_export_formats() -> dict[str, Any]:
    """List the format identifiers, display names and descriptions accepted for export."""
    return {
        "formats": [
            {
                "id": fmt.value,
                "name": fmt.value.upper(),
                "description": _FORMAT_DESCRIPTIONS[fmt],
            }
            for fmt in ExportFormat
        ]
    }


# -----------------------------------------------------------------------------
# Routes — Validation
# -----------------------------------------------------------------------------


@router.post("/validate/eeg")
def validate_eeg_data(request: ValidateEEGRequest) -> dict[str, Any]:
    """Check EEG row lengths, channel count, duration and amplitude in microvolts."""
    return _validate_eeg(request.eeg_data, request.sampling_rate, request.channel_names)


@router.post("/validate/hrv")
def validate_hrv_data(request: ValidateHRVRequest) -> dict[str, Any]:
    """Check interval count, total duration and the percentage outside 200 to 2000 ms."""
    return _validate_hrv(request.rr_intervals, request.min_duration_seconds)


@router.get("/validation/criteria")
def get_validation_criteria() -> dict[str, Any]:
    """List compatibility thresholds. EEG amplitude checks do not detect signal artifacts."""
    return {
        "eeg": {
            "min_duration_seconds": 10,
            "max_amplitude_uV": 500,
            "min_amplitude_uV": 1,
            "min_sampling_rate": 128,
            "recommended_sampling_rate": 256,
            "artifact_detection": True,
        },
        "hrv": {
            "min_rr_intervals": 10,
            "min_duration_seconds": 60,
            "recommended_duration_seconds": 300,
            "physiological_range_ms": [200, 2000],
            "max_artifact_percentage": 20,
        },
    }


# -----------------------------------------------------------------------------
# Routes — Compliance
# -----------------------------------------------------------------------------


@router.get("/compliance/checklist")
def get_compliance_checklist() -> dict[str, Any]:
    """List review prompts for consent, privacy, data quality and export standards."""
    return {
        "checklist": [
            {
                "category": "Informed Consent",
                "items": [
                    "Consent document reviewed and approved by IRB",
                    "Consent version tracked",
                    "Digital signature captured",
                    "Consent withdrawal mechanism available",
                ],
            },
            {
                "category": "Data Privacy",
                "items": [
                    "Data pseudonymisation / anonymisation",
                    "Secure data storage",
                    "Access controls implemented",
                    "Data retention policy defined",
                ],
            },
            {
                "category": "Data Quality",
                "items": [
                    "Automated data validation",
                    "Artifact detection and removal",
                    "Quality metrics calculated",
                    "Data provenance tracked",
                ],
            },
            {
                "category": "Export Standards",
                "items": [
                    "EDF+ format for neurophysiology",
                    "BIDS format for neuroimaging",
                    "Metadata documentation complete",
                    "Reproducibility ensured",
                ],
            },
        ]
    }
