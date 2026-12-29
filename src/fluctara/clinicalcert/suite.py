# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Certification Suite
"""Clinical certification suite: in-process records of submissions, trials and codes.

What it attests, and what it does not:

- **Regulatory content** comes from :mod:`fluctara.clinicalcert.reference`: the contents of
  a 510(k) submission and the requirements of Regulation (EU) 2017/745, with their
  sources. A gap answer is the set difference between what the caller reports as done
  and those contents; nothing is inspected, scored or declared ready.
- **A trial record** holds what its creator supplied. No registry identifier is made up:
  a ClinicalTrials.gov number is stored only when the caller gives one in the registry's
  published format (``NCT`` and eight digits), and it stays unverified, because nothing
  here checks it against the registry. Earlier versions wrote ``NCT`` and eight random
  digits into every trial, which read as a real registration.
- **Procedure codes** are the reference list (CPT 90901, 90875, 90876) with paraphrased
  descriptors and no rates. Earlier versions published invented rates, payer coverage
  fractions, a deleted code (96152) and a nutrition code described as neurofeedback.
- **No regulatory status is recorded or implied**; see
  :data:`~fluctara.clinicalcert.reference.REGULATORY_STATUS`.
"""

from __future__ import annotations

import re
import uuid
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara.clinicalcert.reference import (
    FDA_510K_CONTENTS,
    NO_FEE_SCHEDULE,
    REGULATORY_STATUS,
    certification_route,
    mdr_requirements,
    procedure_codes,
    procedure_codes_naming,
)
from fluctara.contracts.self_tracking_study import adverse_severity_label
from fluctara.first_use import made_once

#: The ClinicalTrials.gov identifier as the registry publishes it: ``NCT`` and eight digits.
NCT_NUMBER_PATTERN = re.compile(r"NCT[0-9]{8}")


class RegulatoryRegion(StrEnum):
    """Identify the region selected by the caller for a submission record."""

    FDA_USA = "fda_usa"
    CE_EU = "ce_eu"
    MHRA_UK = "mhra_uk"
    TGA_AU = "tga_au"
    HEALTH_CANADA = "health_canada"
    PMDA_JAPAN = "pmda_japan"


class DeviceClass(StrEnum):
    """Represent the device class supplied when recording a submission."""

    CLASS_I = "class_i"
    CLASS_II = "class_ii"
    CLASS_III = "class_iii"


class ClinicalTrialPhase(StrEnum):
    """Name the phases used to describe trial records."""

    PRECLINICAL = "preclinical"
    PHASE_1 = "phase_1"
    PHASE_2 = "phase_2"
    PHASE_3 = "phase_3"
    POST_MARKET = "post_market"


class TrialStatus(StrEnum):
    """Name the trial states used in records and summary metrics."""

    PLANNING = "planning"
    RECRUITING = "recruiting"
    ACTIVE = "active"
    COMPLETED = "completed"
    SUSPENDED = "suspended"
    TERMINATED = "terminated"


@dataclass
class RegulatorySubmission:
    """Hold local submission details and any follow-up recorded by the caller."""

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
    """A trial as its creator described it.

    ``nct_number`` is ``None`` unless the creator supplied one; ``nct_number_verified`` is
    always ``False``, because nothing checks a number against the registry yet.
    """

    trial_id: str
    nct_number: str | None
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
    nct_number_verified: bool = False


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


def _now() -> str:
    """Format the current UTC time for a record or event."""
    return datetime.now(UTC).isoformat()


def _uid() -> str:
    """Generate a short local identifier independent of any external registry."""
    return uuid.uuid4().hex[:16]


class RegulatoryPathwayManager:
    """Keep local submissions and compare reported progress with reference checklists."""

    def __init__(self) -> None:
        """Start with an empty collection of submissions."""
        self._submissions: dict[str, RegulatorySubmission] = {}

    def create_submission(
        self,
        region: RegulatoryRegion,
        device_class: DeviceClass,
        submission_type: str,
        product_code: str,
    ) -> RegulatorySubmission:
        """Create a pending record dated in UTC and return the stored object.

        This operation makes no filing with a regulator.
        """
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

    def get_510k_checklist(self) -> list[str]:
        """Return what a 510(k) submission contains; no item is claimed to be prepared."""
        return list(FDA_510K_CONTENTS)

    def get_ce_marking_requirements(self) -> list[dict[str, str]]:
        """Return what Regulation (EU) 2017/745 requires, each with its article."""
        return mdr_requirements()

    def assess_compliance_gap(self, completed_items: list[str]) -> dict[str, Any]:
        """Name the 510(k) contents the caller has not reported as done.

        Only the caller knows what it has prepared, so the answer counts exactly that; it
        inspects no document, scores nothing and declares nothing ready to submit.
        """
        completed = {item.strip().lower() for item in completed_items if item.strip()}
        outstanding = [item for item in FDA_510K_CONTENTS if item.lower() not in completed]
        return {
            "reported_complete": sorted(completed),
            "outstanding": outstanding,
            "total": len(FDA_510K_CONTENTS),
            "regulatory_status": REGULATORY_STATUS,
        }

    def get_submission(self, submission_id: str) -> dict[str, Any] | None:
        """Return a snapshot of a submission, or ``None`` for an unknown identifier."""
        s = self._submissions.get(submission_id)
        return asdict(s) if s else None


class ClinicalTrialManager:
    """Track enrollment counts and reported events for trials held in memory."""

    def __init__(self) -> None:
        """Start with no trials in this manager."""
        self._trials: dict[str, ClinicalTrial] = {}

    def create_trial(
        self,
        template: str,
        sponsor: str,
        principal_investigator: str,
        sites: list[str],
        nct_number: str | None = None,
    ) -> ClinicalTrial:
        """Record a trial; store a ClinicalTrials.gov number only if the caller gives one.

        Parameters
        ----------
        template : str
            Trial design to instantiate.
        sponsor : str
            Organisation sponsoring the trial.
        principal_investigator : str
            Investigator responsible for the trial.
        sites : list[str]
            Locations participating in the trial.
        nct_number : str | None
            ClinicalTrials.gov registration identifier, when available.

        Returns
        -------
        ClinicalTrial
            New trial with its registration and study design.

        Raises
        ------
        ValueError
            If ``nct_number`` is given but is not ``NCT`` followed by eight digits.
        """
        if nct_number is not None and not NCT_NUMBER_PATTERN.fullmatch(nct_number):
            raise ValueError(
                "nct_number must be NCT followed by eight digits, as ClinicalTrials.gov "
                "publishes it"
            )
        tid = _uid()
        tmpl = (
            _EFFICACY_TRIAL_TEMPLATE if template == "efficacy_study" else _EFFICACY_TRIAL_TEMPLATE
        )
        trial = ClinicalTrial(
            trial_id=tid,
            nct_number=nct_number,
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
        """Increment enrollment and return the participant number and timestamp.

        The manager ignores ``participant_data``. An unknown trial returns ``None``.
        At capacity the result contains an error and the count stays unchanged.
        """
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
        """Return a separate receipt for the recorded event, or None for an unknown trial.

        The manager assigns the ID and timestamp. Later edits to the input
        or receipt leave the stored event unchanged.

        Parameters
        ----------
        trial_id : str
            Trial associated with the adverse event.
        event : dict[str, Any]
            Adverse event details for the trial.

        Returns
        -------
        dict[str, Any] | None
            Independent event receipt, or ``None`` for an unknown trial.

        Raises
        ------
        ValueError
            If severity is missing or invalid, or a supplied ``serious`` flag
            is not a boolean. The trial remains unchanged.
        """
        label = adverse_severity_label(event.get("severity"))
        trial = self._trials.get(trial_id)
        if not trial:
            return None
        if not isinstance(event.get("serious", False), bool):
            raise ValueError("serious must be a boolean")
        receipt = {**deepcopy(event), "ae_id": _uid(), "reported_at": _now(), "severity": label}
        trial.adverse_events.append(deepcopy(receipt))
        return receipt

    def get_trial_metrics(self, trial_id: str) -> dict[str, Any] | None:
        """Summarise enrollment, sites, status and event counts, or return ``None`` if absent.

        Enrollment is a percentage rounded to one decimal place. The serious
        event count uses the reported ``serious`` flag independently of severity.
        """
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
        """Return a snapshot including recorded events, or ``None`` for an unknown trial."""
        t = self._trials.get(trial_id)
        return asdict(t) if t else None

    def list_trials(self) -> list[dict[str, Any]]:
        """Return independent trial snapshots in creation order."""
        return [asdict(t) for t in self._trials.values()]


class InsuranceCodeLibrary:
    """The reference procedure codes, without rates."""

    def get_applicable_codes(self, service_type: str) -> list[dict[str, Any]]:
        """Return the codes whose descriptor names ``service_type`` (e.g. ``biofeedback``).

        Which code a clinician bills is theirs to decide; no service-to-code table exists
        here, so the descriptor text is the only basis.
        """
        return procedure_codes_naming(service_type)

    def calculate_reimbursement(self, code: str, units: float, payer: str) -> dict[str, Any]:
        """Refuse an amount; the rates and coverage fractions here are not a fee schedule.

        The method used to multiply a hard-coded rate by a hard-coded coverage fraction and
        publish a gross charge, an estimated reimbursement and a patient responsibility.
        """
        if code not in {entry["code"] for entry in procedure_codes()}:
            return {"error": "unknown code"}
        del units, payer
        return {"code": code, "amount": None, "reason": NO_FEE_SCHEDULE}

    def get_all_codes(self) -> list[dict[str, Any]]:
        """Return every reference procedure code."""
        return list(procedure_codes())


class ClinicalCertificationSuite:
    """Facade over regulatory pathways, clinical trials and insurance codes."""

    def __init__(self) -> None:
        """Create fresh submission and trial managers and a procedure code library."""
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


@made_once
def get_suite() -> ClinicalCertificationSuite:
    """Return the shared suite for this module, creating it on first use."""
    global _instance
    if _instance is None:
        _instance = ClinicalCertificationSuite()
    return _instance
