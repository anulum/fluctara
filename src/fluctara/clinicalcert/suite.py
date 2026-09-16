# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Certification Suite
"""Clinical certification suite.

FDA/CE regulatory pathways, clinical trials, insurance reimbursement.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara.clinicalcert.reference import (
    NO_FEE_SCHEDULE,
    REGULATORY_STATUS,
    certification_route,
)


class RegulatoryRegion(StrEnum):
    FDA_USA = "fda_usa"
    CE_EU = "ce_eu"
    MHRA_UK = "mhra_uk"
    TGA_AU = "tga_au"
    HEALTH_CANADA = "health_canada"
    PMDA_JAPAN = "pmda_japan"


class DeviceClass(StrEnum):
    CLASS_I = "class_i"
    CLASS_II = "class_ii"
    CLASS_III = "class_iii"


class ClinicalTrialPhase(StrEnum):
    PRECLINICAL = "preclinical"
    PHASE_1 = "phase_1"
    PHASE_2 = "phase_2"
    PHASE_3 = "phase_3"
    POST_MARKET = "post_market"


class TrialStatus(StrEnum):
    PLANNING = "planning"
    RECRUITING = "recruiting"
    ACTIVE = "active"
    COMPLETED = "completed"
    SUSPENDED = "suspended"
    TERMINATED = "terminated"


@dataclass
class RegulatorySubmission:
    submission_id: str
    region: str
    device_class: str
    submission_type: str
    product_code: str
    submission_date: str
    status: str = "pending"
    deficiency_letters: list[dict[str, Any]] = field(default_factory=list)
    approval_date: str | None = None
    clearance_number: str | None = None


@dataclass
class ClinicalTrial:
    trial_id: str
    nct_number: str
    title: str
    phase: str
    status: str
    sponsor: str
    principal_investigator: str
    sites: list[str]
    target_enrollment: int
    current_enrollment: int = 0
    start_date: str = ""
    estimated_end_date: str = ""
    primary_endpoints: list[str] = field(default_factory=list)
    secondary_endpoints: list[str] = field(default_factory=list)
    irb_approvals: list[dict[str, Any]] = field(default_factory=list)
    adverse_events: list[dict[str, Any]] = field(default_factory=list)
    interim_results: dict[str, Any] = field(default_factory=dict)


@dataclass
class InsuranceCode:
    code: str
    code_system: str
    description: str
    unit: str
    rate: float
    effective_date: str
    payer_coverage: dict[str, float] = field(default_factory=dict)


_510K_CHECKLIST = [
    {"item": "Device description and intended use", "required": True, "status": "pending"},
    {
        "item": "Substantial equivalence comparison to predicate device",
        "required": True,
        "status": "pending",
    },
    {"item": "Performance testing data (bench)", "required": True, "status": "pending"},
    {"item": "Biocompatibility data (ISO 10993)", "required": True, "status": "pending"},
    {"item": "Software documentation (IEC 62304)", "required": True, "status": "pending"},
    {"item": "Electromagnetic compatibility (EMC) testing", "required": True, "status": "pending"},
    {"item": "Labeling and instructions for use", "required": True, "status": "pending"},
    {"item": "Clinical data (if applicable)", "required": False, "status": "optional"},
    {"item": "Risk management file (ISO 14971)", "required": True, "status": "pending"},
    {"item": "Quality system compliance (21 CFR Part 820)", "required": True, "status": "pending"},
]

_CE_REQUIREMENTS = [
    {"requirement": "Technical documentation (Annex II/III MDR)", "regulation": "EU MDR 2017/745"},
    {"requirement": "Clinical evaluation report (CER)", "regulation": "EU MDR 2017/745 Annex XIV"},
    {"requirement": "Post-market surveillance plan", "regulation": "EU MDR 2017/745 Art. 84"},
    {"requirement": "Unique device identification (UDI)", "regulation": "EU MDR 2017/745 Art. 27"},
    {
        "requirement": "Notified body involvement (Class IIa+)",
        "regulation": "EU MDR 2017/745 Art. 52",
    },
    {"requirement": "Declaration of conformity", "regulation": "EU MDR 2017/745 Art. 19"},
    {"requirement": "EUDAMED registration", "regulation": "EU MDR 2017/745 Art. 29"},
    {"requirement": "Risk management (ISO 14971)", "regulation": "EN ISO 14971:2019"},
    {"requirement": "Usability engineering (IEC 62366-1)", "regulation": "EN IEC 62366-1:2015"},
]

_INSURANCE_CODES: dict[str, InsuranceCode] = {
    "90901": InsuranceCode(
        code="90901",
        code_system="CPT",
        description="Biofeedback training, any modality",
        unit="session",
        rate=45.00,
        effective_date="2024-01-01",
        payer_coverage={
            "medicare": 0.80,
            "medicaid": 0.65,
            "blue_cross": 0.90,
            "aetna": 0.85,
            "united_healthcare": 0.88,
        },
    ),
    "90912": InsuranceCode(
        code="90912",
        code_system="CPT",
        description="Biofeedback training, initial 30 minutes",
        unit="session",
        rate=52.00,
        effective_date="2024-01-01",
        payer_coverage={
            "medicare": 0.80,
            "medicaid": 0.65,
            "blue_cross": 0.90,
            "aetna": 0.85,
            "united_healthcare": 0.88,
        },
    ),
    "96152": InsuranceCode(
        code="96152",
        code_system="CPT",
        description="Health and behavior intervention, each 15 minutes",
        unit="15min",
        rate=38.00,
        effective_date="2024-01-01",
        payer_coverage={
            "medicare": 0.80,
            "medicaid": 0.65,
            "blue_cross": 0.90,
            "aetna": 0.85,
            "united_healthcare": 0.88,
        },
    ),
    "S9470": InsuranceCode(
        code="S9470",
        code_system="HCPCS",
        description="Nutritional counseling, per session (neurofeedback supplemental)",
        unit="session",
        rate=65.00,
        effective_date="2024-01-01",
        payer_coverage={
            "medicare": 0.00,
            "medicaid": 0.65,
            "blue_cross": 0.90,
            "aetna": 0.85,
            "united_healthcare": 0.88,
        },
    ),
}

_SERVICE_CODE_MAP: dict[str, list[str]] = {
    "biofeedback": ["90901", "90912"],
    "neurofeedback": ["90901", "90912", "96152"],
    "health_behavior": ["96152"],
    "wellness": ["S9470"],
}

_EFFICACY_TRIAL_TEMPLATE: dict[str, Any] = {
    "phase": ClinicalTrialPhase.PHASE_2.value,
    "target_enrollment": 120,
    "primary_endpoints": [
        "Change in target symptom score (validated instrument) at 8 weeks",
        "Responder rate (≥50% improvement) at 8 weeks",
    ],
    "secondary_endpoints": [
        "Quality of life (SF-36) at 4 and 8 weeks",
        "Protocol adherence rate",
        "Adverse event incidence",
        "EEG band power changes at target frequency",
    ],
    "duration_weeks": 8,
    "status": TrialStatus.PLANNING.value,
}

_CERTIFICATION_ROADMAP_PHASES: list[dict[str, Any]] = [
    {
        "phase": 1,
        "name": "Regulatory Strategy",
        "duration_months": "1-2",
        "activities": [
            "Pre-submission meeting with FDA (Q-Sub)",
            "Identify predicate devices for 510(k)",
            "Gap analysis against IEC 62304 / IEC 62366",
            "Select CE Notified Body",
        ],
        "estimated_cost_usd": 25000,
    },
    {
        "phase": 2,
        "name": "Design Controls & Documentation",
        "duration_months": "3-6",
        "activities": [
            "Establish quality management system (21 CFR 820 / ISO 13485)",
            "Complete risk management file (ISO 14971)",
            "Software lifecycle documentation (IEC 62304)",
            "Usability engineering file (IEC 62366)",
        ],
        "estimated_cost_usd": 75000,
    },
    {
        "phase": 3,
        "name": "Verification & Validation Testing",
        "duration_months": "4-8",
        "activities": [
            "Bench testing (performance, safety)",
            "EMC / electrical safety testing",
            "Biocompatibility testing (ISO 10993)",
            "Software verification and validation",
            "Summative usability study",
        ],
        "estimated_cost_usd": 100000,
    },
    {
        "phase": 4,
        "name": "Clinical Evidence",
        "duration_months": "6-12",
        "activities": [
            "IRB submission and approval",
            "Phase 2 efficacy study (120 participants, 8 weeks)",
            "Clinical evaluation report",
            "Interim safety review",
        ],
        "estimated_cost_usd": 200000,
    },
    {
        "phase": 5,
        "name": "Submission & Clearance",
        "duration_months": "3-6",
        "activities": [
            "510(k) submission to FDA",
            "CE technical file to Notified Body",
            "Response to deficiency letters",
            "Post-market surveillance planning",
        ],
        "estimated_cost_usd": 50000,
    },
]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _uid() -> str:
    return uuid.uuid4().hex[:16]


class RegulatoryPathwayManager:
    def __init__(self) -> None:
        self._submissions: dict[str, RegulatorySubmission] = {}

    def create_submission(
        self,
        region: RegulatoryRegion,
        device_class: DeviceClass,
        submission_type: str,
        product_code: str,
    ) -> RegulatorySubmission:
        sid = _uid()
        sub = RegulatorySubmission(
            submission_id=sid,
            region=region.value,
            device_class=device_class.value,
            submission_type=submission_type,
            product_code=product_code,
            submission_date=_now()[:10],
        )
        self._submissions[sid] = sub
        return sub

    def get_510k_checklist(self) -> list[dict[str, Any]]:
        return list(_510K_CHECKLIST)

    def get_ce_marking_requirements(self) -> list[dict[str, str]]:
        return list(_CE_REQUIREMENTS)

    def assess_compliance_gap(self, completed_items: list[str]) -> dict[str, Any]:
        checklist = self.get_510k_checklist()
        done = set(completed_items)
        gaps = [item for item in checklist if item["required"] and item["item"] not in done]
        score = (len(checklist) - len(gaps)) / len(checklist) * 100
        return {
            "total_items": len(checklist),
            "completed": len(checklist) - len(gaps),
            "gaps": gaps,
            "compliance_score_pct": round(score, 1),
            "ready_to_submit": len(gaps) == 0,
        }

    def get_submission(self, submission_id: str) -> dict[str, Any] | None:
        s = self._submissions.get(submission_id)
        return asdict(s) if s else None


class ClinicalTrialManager:
    def __init__(self) -> None:
        self._trials: dict[str, ClinicalTrial] = {}

    def create_trial(
        self,
        template: str,
        sponsor: str,
        principal_investigator: str,
        sites: list[str],
    ) -> ClinicalTrial:
        tid = _uid()
        nct = f"NCT{uuid.uuid4().int % 100000000:08d}"
        tmpl = (
            _EFFICACY_TRIAL_TEMPLATE if template == "efficacy_study" else _EFFICACY_TRIAL_TEMPLATE
        )
        trial = ClinicalTrial(
            trial_id=tid,
            nct_number=nct,
            title=f"Efficacy and Safety Study of Fluctara ({sponsor})",
            phase=tmpl["phase"],
            status=tmpl["status"],
            sponsor=sponsor,
            principal_investigator=principal_investigator,
            sites=sites,
            target_enrollment=tmpl["target_enrollment"],
            start_date=_now()[:10],
            estimated_end_date="",
            primary_endpoints=list(tmpl["primary_endpoints"]),
            secondary_endpoints=list(tmpl["secondary_endpoints"]),
        )
        self._trials[tid] = trial
        return trial

    def enroll_participant(
        self, trial_id: str, participant_data: dict[str, Any]
    ) -> dict[str, Any] | None:
        trial = self._trials.get(trial_id)
        if not trial:
            return None
        if trial.current_enrollment >= trial.target_enrollment:
            return {"error": "enrollment complete"}
        trial.current_enrollment += 1
        return {
            "trial_id": trial_id,
            "participant_number": trial.current_enrollment,
            "enrolled_at": _now(),
        }

    def report_adverse_event(self, trial_id: str, event: dict[str, Any]) -> dict[str, Any] | None:
        trial = self._trials.get(trial_id)
        if not trial:
            return None
        ae = {"ae_id": _uid(), "reported_at": _now(), **event}
        trial.adverse_events.append(ae)
        return ae

    def get_trial_metrics(self, trial_id: str) -> dict[str, Any] | None:
        trial = self._trials.get(trial_id)
        if not trial:
            return None
        return {
            "trial_id": trial_id,
            "enrollment_pct": round(trial.current_enrollment / trial.target_enrollment * 100, 1),
            "current_enrollment": trial.current_enrollment,
            "target_enrollment": trial.target_enrollment,
            "ae_count": len(trial.adverse_events),
            "serious_ae_count": sum(1 for ae in trial.adverse_events if ae.get("serious", False)),
            "sites": len(trial.sites),
            "status": trial.status,
        }

    def get_trial(self, trial_id: str) -> dict[str, Any] | None:
        t = self._trials.get(trial_id)
        return asdict(t) if t else None

    def list_trials(self) -> list[dict[str, Any]]:
        return [asdict(t) for t in self._trials.values()]


class InsuranceCodeLibrary:
    """Insurance code catalogue and reimbursement calculation."""

    def get_applicable_codes(self, service_type: str) -> list[dict[str, Any]]:
        code_ids = _SERVICE_CODE_MAP.get(service_type, [])
        return [asdict(_INSURANCE_CODES[cid]) for cid in code_ids if cid in _INSURANCE_CODES]

    def calculate_reimbursement(self, code: str, units: float, payer: str) -> dict[str, Any]:
        """Refuse an amount; the rates and coverage fractions here are not a fee schedule.

        The method used to multiply a hard-coded rate by a hard-coded coverage fraction and
        publish a gross charge, an estimated reimbursement and a patient responsibility.
        """
        if code not in _INSURANCE_CODES:
            return {"error": "unknown code"}
        del units, payer
        return {"code": code, "amount": None, "reason": NO_FEE_SCHEDULE}

    def get_all_codes(self) -> list[dict[str, Any]]:
        return [asdict(ic) for ic in _INSURANCE_CODES.values()]


class ClinicalCertificationSuite:
    """Facade over regulatory pathways, clinical trials and insurance codes."""

    def __init__(self) -> None:
        self.regulatory = RegulatoryPathwayManager()
        self.trials = ClinicalTrialManager()
        self.insurance = InsuranceCodeLibrary()

    def get_certification_roadmap(self) -> dict[str, Any]:
        """Return the certification route with the rules behind each step.

        The roadmap used to carry a cost of 250 000 to 500 000 US dollars, a baseline
        estimate summed from per-phase figures, an 18 to 24 month timeline and a
        recommended device class. Nobody costed, scheduled or classified anything; what a
        route involves is knowable, what it will cost this product is not.
        """
        return {
            "phases": certification_route(),
            "regulatory_status": REGULATORY_STATUS,
        }


_instance: ClinicalCertificationSuite | None = None


def get_suite() -> ClinicalCertificationSuite:
    global _instance
    if _instance is None:
        _instance = ClinicalCertificationSuite()
    return _instance
