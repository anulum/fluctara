# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for Clinical Certification (Phase 23)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.clinicalcert.engine import (
    ClinicalCertificationManager,
    DeviceClass,
    RegulatoryRegion,
)

router = APIRouter(prefix="/api/v1/clinicalcert", tags=["clinicalcert"])

_engine: ClinicalCertificationManager | None = None


def _lazy() -> ClinicalCertificationManager:
    global _engine
    if _engine is None:
        _engine = ClinicalCertificationManager()
    return _engine


class CreateSubmissionRequest(BaseModel):
    region: RegulatoryRegion
    device_class: DeviceClass
    submission_type: str
    product_code: str


class ComplianceGapRequest(BaseModel):
    completed_items: list[str] = Field(default_factory=list)


class CreateTrialRequest(BaseModel):
    template: str = "efficacy_study"
    sponsor: str
    principal_investigator: str
    sites: list[str] = Field(default_factory=list)


class EnrollParticipantRequest(BaseModel):
    participant_id: str
    site: str
    consent_date: str = ""
    demographics: dict = Field(default_factory=dict)


class AdverseEventRequest(BaseModel):
    description: str
    severity: str = "mild"
    serious: bool = False
    site: str = ""
    relatedness: str = "unrelated"


class ReimbursementRequest(BaseModel):
    code: str
    units: float = Field(1.0, gt=0)
    payer: str


# --- Roadmap ---


@router.get("/roadmap")
def get_roadmap():
    return _lazy().get_certification_roadmap()


# --- Regulatory ---


@router.post("/regulatory/submissions")
def create_submission(req: CreateSubmissionRequest):
    result = _lazy().regulatory.create_submission(
        req.region,
        req.device_class,
        req.submission_type,
        req.product_code,
    )
    return asdict(result)


@router.get("/regulatory/submissions/{submission_id}")
def get_submission(submission_id: str):
    result = _lazy().regulatory.get_submission(submission_id)
    if not result:
        raise HTTPException(404, "Submission not found")
    return result


@router.get("/regulatory/510k/checklist")
def get_510k_checklist():
    return {"checklist": _lazy().regulatory.get_510k_checklist()}


@router.get("/regulatory/ce/requirements")
def get_ce_requirements():
    return {"requirements": _lazy().regulatory.get_ce_marking_requirements()}


@router.post("/regulatory/compliance-gap")
def assess_compliance_gap(req: ComplianceGapRequest):
    return _lazy().regulatory.assess_compliance_gap(req.completed_items)


# --- Clinical trials ---


@router.post("/trials")
def create_trial(req: CreateTrialRequest):
    result = _lazy().trials.create_trial(
        req.template,
        req.sponsor,
        req.principal_investigator,
        req.sites,
    )
    return asdict(result)


@router.get("/trials")
def list_trials():
    return {"trials": _lazy().trials.list_trials()}


@router.get("/trials/{trial_id}")
def get_trial(trial_id: str):
    result = _lazy().trials.get_trial(trial_id)
    if not result:
        raise HTTPException(404, "Trial not found")
    return result


@router.post("/trials/{trial_id}/enroll")
def enroll_participant(trial_id: str, req: EnrollParticipantRequest):
    result = _lazy().trials.enroll_participant(trial_id, req.model_dump())
    if result is None:
        raise HTTPException(404, "Trial not found")
    return result


@router.post("/trials/{trial_id}/adverse-event")
def report_adverse_event(trial_id: str, req: AdverseEventRequest):
    result = _lazy().trials.report_adverse_event(trial_id, req.model_dump())
    if not result:
        raise HTTPException(404, "Trial not found")
    return result


@router.get("/trials/{trial_id}/metrics")
def get_trial_metrics(trial_id: str):
    result = _lazy().trials.get_trial_metrics(trial_id)
    if not result:
        raise HTTPException(404, "Trial not found")
    return result


# --- Insurance ---


@router.get("/insurance/codes")
def get_all_codes():
    return {"codes": _lazy().insurance.get_all_codes()}


@router.get("/insurance/codes/{service_type}")
def get_applicable_codes(service_type: str):
    return {"codes": _lazy().insurance.get_applicable_codes(service_type)}


@router.post("/insurance/reimbursement")
def calculate_reimbursement(req: ReimbursementRequest):
    return _lazy().insurance.calculate_reimbursement(req.code, req.units, req.payer)
