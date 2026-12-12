# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Core Standalone Compatibility (Batch D)
"""Standalone-compatible /api/v3/research-core/* routes.

Ports the 11 routes exposed by `add_phase26_30_endpoints.py` in the CCW
standalone application — study creation, IRB approval, participant
enrolment, study export, templates, paired t-test, one-way ANOVA, and
publication abstract generation.

**Authorisation (lead first):**
- Every study is bound to the account that created it (`user_id` on the
  record). Reads, IRB approval, participant enrolment, listing and export
  resolve ownership through `_require_owned_study`, which returns 404
  (identical to "missing") for a study owned by another account — no
  existence oracle. `list_participants` returns an empty list for an
  unknown-or-unowned study (its documented "no such study" shape) rather
  than leaking a 404. `/status` counts only the caller's own studies and
  participants. The stateless template and analysis routes
  (`templates`, `ttest`, `anova`, `generate-abstract`) carry no per-user
  state and are guarded by bearer authentication alone.

**Caveats (lead first):**
- Closed-form paired t-test and one-way ANOVA. The p-values are exact
  (Student-t and F upper tails via the regularised incomplete beta in
  `fluctara.stats`, validated against `scipy.stats`), not approximations.
- Publication abstract is template-driven, not LLM-generated.
- Export returns metadata only; no actual file output.
- In-memory state resets on restart.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara import stats
from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/research-core", tags=["research-core"])


class StudyStatus(StrEnum):
    DRAFT = "draft"
    IRB_PENDING = "irb_pending"
    ENROLLING = "enrolling"
    ACTIVE = "active"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class ParticipantStatus(StrEnum):
    ENROLLED = "enrolled"
    ACTIVE = "active"
    COMPLETED = "completed"
    WITHDRAWN = "withdrawn"


_STUDY_TEMPLATES: tuple[str, ...] = (
    "rct_parallel",
    "rct_crossover",
    "observational_cohort",
    "case_control",
    "single_arm_feasibility",
    "n_of_1",
)


class StudyCreateRequest(BaseModel):
    title: str
    pi_name: str
    institution: str
    study_type: str = "rct_parallel"
    description: str = ""
    target_n: int = Field(100, ge=1, le=100000)


class IRBApprovalRequest(BaseModel):
    irb_number: str = ""


class ParticipantEnrollRequest(BaseModel):
    demographics: dict[str, Any] = Field(default_factory=dict)
    consent_version: str = "1.0"


class ExportRequest(BaseModel):
    format: str = "csv"
    include_pii: bool = False


class TTestRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    pre_data: list[float] = Field(..., min_length=2)
    post_data: list[float] = Field(..., min_length=2)


class AnovaRequest(BaseModel):
    """Supply at least two groups of finite measurements for one-way ANOVA."""

    model_config = ConfigDict(allow_inf_nan=False)
    groups: list[list[float]] = Field(..., min_length=2)


class AbstractRequest(BaseModel):
    title: str
    methods: str
    results: str
    conclusions: str


_LOCK = RLock()
_studies: dict[str, dict[str, Any]] = {}
_participants: dict[str, list[dict[str, Any]]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _variance(values: list[float], mean: float) -> float:
    # Caller (paired t-test) guarantees len >= 2 via pydantic min_length.
    return sum((v - mean) ** 2 for v in values) / (len(values) - 1)


def _paired_ttest(pre: list[float], post: list[float]) -> dict[str, Any]:
    if len(pre) != len(post):
        raise HTTPException(400, "pre_data and post_data must have equal length")
    diffs = [post[i] - pre[i] for i in range(len(pre))]
    mean_diff = _mean(diffs)
    var_diff = _variance(diffs, mean_diff)
    n = len(diffs)
    if var_diff == 0.0:
        t_stat = float("inf") if mean_diff != 0 else 0.0
    else:
        t_stat = mean_diff / math.sqrt(var_diff / n)
    df = n - 1
    # Exact two-tailed p from the Student-t distribution (regularised incomplete
    # beta), replacing the former sigmoid approximation.
    p_value = stats.student_t_two_tailed_p(t_stat, df)
    return {
        "t_statistic": round(t_stat, 4) if math.isfinite(t_stat) else None,
        "degrees_of_freedom": df,
        "p_value": round(p_value, 4),
        "mean_difference": round(mean_diff, 4),
        "significant": p_value < 0.05,
    }


def _one_way_anova(groups: list[list[float]]) -> dict[str, Any]:
    """Compute the classical F ratio, distinguishing undefined and infinite results."""
    if any(len(g) < 2 for g in groups):
        raise HTTPException(400, "Each group must have at least 2 samples")
    n_total = sum(map(len, groups))
    df_between = len(groups) - 1
    df_within = n_total - len(groups)
    if all(value == groups[0][0] for group in groups for value in group):
        return {
            "f_statistic": None,
            "df_between": df_between,
            "df_within": df_within,
            "p_value": None,
            "significant": False,
        }

    # A common power-of-two rescaling keeps squares in range without changing F.
    # Center each group locally so repeated decimals have exactly zero residual.
    exponent = math.frexp(max(abs(x) for group in groups for x in group))[1]
    origin = math.ldexp(groups[0][0], -exponent)
    means: list[tuple[int, float]] = []
    ss_within = 0.0
    for group in groups:
        anchor = math.ldexp(group[0], -exponent)
        offsets = [math.ldexp(x, -exponent) - anchor for x in group]
        shift = math.fsum(offsets) / len(group)
        means.append((len(group), (anchor - origin) + shift))
        ss_within += math.fsum((x - shift) ** 2 for x in offsets)
    grand_mean = math.fsum(size * mean for size, mean in means) / n_total
    ss_between = math.fsum(size * (mean - grand_mean) ** 2 for size, mean in means)
    ms_within = ss_within / df_within
    f_stat = (ss_between / df_between) / ms_within if ms_within else math.inf
    p_value = stats.f_sf(f_stat, df_between, df_within)
    return {
        "f_statistic": round(f_stat, 4) if math.isfinite(f_stat) else None,
        "df_between": df_between,
        "df_within": df_within,
        "p_value": round(p_value, 4),
        "significant": p_value < 0.05,
    }


def _owned_study_ids(user_id: str) -> set[str]:
    return {sid for sid, s in _studies.items() if s.get("user_id") == user_id}


def _require_owned_study(study_id: str, user_id: str) -> dict[str, Any]:
    study = _studies.get(study_id)
    if study is None or study.get("user_id") != user_id:
        raise HTTPException(404, "Study not found")
    return study


# -----------------------------------------------------------------------------
# Routes — Status + Studies
# -----------------------------------------------------------------------------


@router.get("/status")
def research_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        owned = _owned_study_ids(user_id)
        return {
            "service": "research-core",
            "phase": 28,
            "available": True,
            "total_studies": len(owned),
            "total_participants": sum(len(_participants.get(sid, ())) for sid in owned),
            "templates": list(_STUDY_TEMPLATES),
        }


@router.post("/study/create")
def create_study(
    request: StudyCreateRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    if request.study_type not in _STUDY_TEMPLATES:
        raise HTTPException(400, f"Unknown study type: {request.study_type}")
    study_id = f"study_{uuid.uuid4().hex[:10]}"
    study = {
        "study_id": study_id,
        "user_id": user_id,
        "title": request.title,
        "pi_name": request.pi_name,
        "institution": request.institution,
        "study_type": request.study_type,
        "description": request.description,
        "target_n": request.target_n,
        "current_n": 0,
        "irb_approved": False,
        "irb_number": None,
        "status": StudyStatus.DRAFT.value,
        "created_at": _now_iso(),
    }
    with _LOCK:
        _studies[study_id] = study
    return {
        "study_id": study_id,
        "title": study["title"],
        "status": study["status"],
    }


@router.get("/study/{study_id}")
def get_study(study_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
    return {
        "study_id": study["study_id"],
        "title": study["title"],
        "pi_name": study["pi_name"],
        "institution": study["institution"],
        "status": study["status"],
        "target_n": study["target_n"],
        "current_n": study["current_n"],
        "irb_approved": study["irb_approved"],
    }


@router.post("/study/{study_id}/approve-irb")
def approve_irb(
    study_id: str,
    request: IRBApprovalRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
        study["irb_approved"] = True
        study["irb_number"] = request.irb_number
        study["status"] = StudyStatus.IRB_PENDING.value
    return {"success": True, "irb_number": request.irb_number}


@router.post("/study/{study_id}/participant/enroll")
def enroll_participant(
    study_id: str,
    request: ParticipantEnrollRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        study = _require_owned_study(study_id, user_id)
        participant_id = f"p_{uuid.uuid4().hex[:10]}"
        participant = {
            "participant_id": participant_id,
            "study_id": study_id,
            "status": ParticipantStatus.ENROLLED.value,
            "demographics": dict(request.demographics),
            "consent_version": request.consent_version,
            "enrolled_at": _now_iso(),
        }
        _participants.setdefault(study_id, []).append(participant)
        study["current_n"] = len(_participants[study_id])
        if study["status"] == StudyStatus.DRAFT.value:
            study["status"] = StudyStatus.ENROLLING.value
    return {
        "participant_id": participant_id,
        "study_id": study_id,
        "status": participant["status"],
    }


@router.get("/study/{study_id}/participants")
def list_participants(study_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        study = _studies.get(study_id)
        if study is None or study.get("user_id") != user_id:
            return {"participants": []}
        participants = list(_participants.get(study_id, ()))
    return {
        "participants": [
            {
                "participant_id": p["participant_id"],
                "status": p["status"],
                "enrolled_at": p["enrolled_at"],
            }
            for p in participants
        ]
    }


@router.post("/study/{study_id}/export")
def export_study_data(
    study_id: str,
    request: ExportRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        _require_owned_study(study_id, user_id)
        participant_count = len(_participants.get(study_id, ()))
    return {
        "study_id": study_id,
        "format": request.format,
        "include_pii": request.include_pii,
        "participant_count": participant_count,
        "exported_at": _now_iso(),
    }


# -----------------------------------------------------------------------------
# Routes — Templates + Analysis
# -----------------------------------------------------------------------------


@router.get("/templates")
def list_study_templates(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {"templates": list(_STUDY_TEMPLATES)}


@router.post("/analysis/ttest")
def run_ttest(
    request: TTestRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _paired_ttest(request.pre_data, request.post_data)


@router.post("/analysis/anova")
def run_anova(
    request: AnovaRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compare group means using the upper tail of the F distribution.

    Each group needs at least two observations. Identical constant samples
    have no defined F or p value. Both fields are null and significant is false.
    Distinct constant groups give an infinite F (null in JSON) and p = 0.
    """
    return _one_way_anova(request.groups)


@router.post("/publication/generate-abstract")
def generate_abstract(
    request: AbstractRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    abstract = (
        f"**{request.title}**\n\n"
        f"**Methods:** {request.methods}\n\n"
        f"**Results:** {request.results}\n\n"
        f"**Conclusions:** {request.conclusions}"
    )
    word_count = sum(
        len(s.split()) for s in (request.methods, request.results, request.conclusions)
    )
    return {
        "abstract": abstract,
        "word_count": word_count,
        "title": request.title,
        "generated_at": _now_iso(),
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s research-core studies and their enrolled participants."""
    removed = 0
    with _LOCK:
        owned_studies = [sid for sid, study in _studies.items() if study.get("user_id") == user_id]
        for sid in owned_studies:
            del _studies[sid]
            parts = _participants.pop(sid, [])
            removed += 1 + len(parts)
    return removed
