# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinicalcert
"""REST endpoints for Clinical Certification — ORM-backed.

Authorisation. A regulatory submission and a clinical trial are private work
products of the account that files them: the owner is bound from the bearer
token, never from the request body, and every read, list and mutation resolves
through that owner. A non-owner is refused identically to a missing record
(``404``, no existence oracle), so a guessed identifier leaks nothing —
submission product codes, trial sponsors and rosters, participant enrolment and
adverse-event reporting are all confined to the filing account. Trial
sub-resources (enrol, adverse-event, metrics) gate through the owned trial.

The regulatory roadmap, 510(k) and CE checklists, the compliance-gap
calculator, the insurance-code directory and the reimbursement calculator are
deliberately shared reference surfaces — static regulatory content and
stateless calculators that carry no per-account data — and stay readable by any
authenticated caller.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.clinicalcert.orm_store import ORMCertificationStore
from fluctara.clinicalcert.suite import DeviceClass, RegulatoryRegion
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/clinicalcert", tags=["clinicalcert"])


def _engine(db: Session = Depends(get_db)) -> ORMCertificationStore:
    return ORMCertificationStore(db=db)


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
    demographics: dict[str, Any] = Field(default_factory=dict)


class AdverseEventRequest(BaseModel):
    description: str
    severity: str = "mild"
    serious: bool = False
    site: str = ""
    relatedness: str = "unrelated"


class ReimbursementRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    code: str
    units: float = Field(1.0, gt=0)
    payer: str


@router.get("/roadmap")
def get_roadmap(eng: ORMCertificationStore = Depends(_engine)) -> Any:
    return eng.get_roadmap()


@router.post("/regulatory/submissions")
def create_submission(
    req: CreateSubmissionRequest,
    eng: ORMCertificationStore = Depends(_engine),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    return eng.create_submission(
        user_id,
        req.product_code,
        region=req.region.value,
        device_class=req.device_class.value,
        submission_type=req.submission_type,
    )


@router.get("/regulatory/submissions/{submission_id}")
def get_submission(
    submission_id: str,
    eng: ORMCertificationStore = Depends(_engine),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    result = eng.get_submission(submission_id, user_id=user_id)
    if not result:
        raise HTTPException(404, "Submission not found")
    return result


@router.get("/regulatory/510k/checklist")
def get_510k_checklist(eng: ORMCertificationStore = Depends(_engine)) -> Any:
    return {"checklist": eng.get_510k_checklist()}


@router.get("/regulatory/ce/requirements")
def get_ce_requirements(eng: ORMCertificationStore = Depends(_engine)) -> Any:
    return {"requirements": eng.get_ce_requirements()}


@router.post("/regulatory/compliance-gap")
def assess_compliance_gap(
    req: ComplianceGapRequest,
    eng: ORMCertificationStore = Depends(_engine),
) -> Any:
    return eng.assess_compliance_gap(req.completed_items)


@router.post("/trials")
def create_trial(
    req: CreateTrialRequest,
    eng: ORMCertificationStore = Depends(_engine),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    return eng.register_trial(
        req.template,
        req.sponsor,
        owner_id=user_id,
        principal_investigator=req.principal_investigator,
        sites=req.sites,
    )


@router.get("/trials")
def list_trials(
    eng: ORMCertificationStore = Depends(_engine),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    return {"trials": eng.list_trials(user_id=user_id)}


@router.get("/trials/{trial_id}")
def get_trial(
    trial_id: str,
    eng: ORMCertificationStore = Depends(_engine),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    result = eng.get_trial(trial_id, user_id=user_id)
    if not result:
        raise HTTPException(404, "Trial not found")
    return result


@router.post("/trials/{trial_id}/enroll")
def enroll_participant(
    trial_id: str,
    req: EnrollParticipantRequest,
    eng: ORMCertificationStore = Depends(_engine),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    result = eng.enroll_participant(trial_id, req.model_dump(), user_id=user_id)
    if result is None:
        raise HTTPException(404, "Trial not found")
    return result


@router.post("/trials/{trial_id}/adverse-event")
def report_adverse_event(
    trial_id: str,
    req: AdverseEventRequest,
    eng: ORMCertificationStore = Depends(_engine),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    result = eng.report_adverse_event(trial_id, req.model_dump(), user_id=user_id)
    if not result:
        raise HTTPException(404, "Trial not found")
    return result


@router.get("/trials/{trial_id}/metrics")
def get_trial_metrics(
    trial_id: str,
    eng: ORMCertificationStore = Depends(_engine),
    user_id: str = Depends(get_current_user_id),
) -> Any:
    result = eng.get_trial_metrics(trial_id, user_id=user_id)
    if not result:
        raise HTTPException(404, "Trial not found")
    return result


@router.get("/insurance/codes")
def get_all_codes(eng: ORMCertificationStore = Depends(_engine)) -> Any:
    return {"codes": eng.list_insurance_codes()}


@router.get("/insurance/codes/{service_type}")
def get_applicable_codes(service_type: str, eng: ORMCertificationStore = Depends(_engine)) -> Any:
    codes = eng.list_insurance_codes()
    return {"codes": [c for c in codes if c.get("category") == service_type]}


@router.post("/insurance/reimbursement")
def calculate_reimbursement(
    req: ReimbursementRequest,
    eng: ORMCertificationStore = Depends(_engine),
) -> Any:
    return eng.calculate_reimbursement(req.code, req.units, req.payer)
