# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personalization
"""Personalization and questionnaire API routes.

Profile and preference state persists through
:class:`~fluctara.personalization.profile_store.UserPersonalizationStore`
(engine ``"personalization"``), so a saved profile survives a process restart
and its contraindication flags drive the ``/validate`` and ``/recommend``
answers. Recommendations are derived from the stored profile via the same
research-parameter catalogue the personalize endpoint uses — nothing is
fabricated; without a stored profile the documented starter defaults are
served.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import (
    get_rights_store,
    require_biometric_choice,
    require_processing_allowed,
)
from fluctara.db.deps import Session, get_db
from fluctara.personalization.orm_questionnaire import ORMQuestionnaireManager, response_lock
from fluctara.personalization.profile_builder import ResonanceProfileBuilder, UserProfile
from fluctara.personalization.profile_store import UserPersonalizationStore
from fluctara.personalization.questionnaire import Timing
from fluctara.personalization.research_params import (
    EVIDENCE_PRESETS,
    SESSION_STANDARD,
    check_contraindications,
    validate_carrier_beat,
)
from fluctara.platform.orm_identity import ensure_orm_user
from fluctara.privacy.registry import ProcessingAction

router = APIRouter(prefix="/api/v1/personalization", tags=["personalization"])


def _suite(db: Session = Depends(get_db)) -> UserPersonalizationStore:
    return UserPersonalizationStore(db=db)


def _questionnaire(db: Session = Depends(get_db)) -> ORMQuestionnaireManager:
    return ORMQuestionnaireManager(db)


class PersonalizeRequest(BaseModel):
    intent: str = "relaxation"
    duration_min: float = Field(default=30.0, ge=5.0, le=120.0)
    current_hour: int | None = Field(default=None, ge=0, le=23)
    age: int | None = Field(default=None, ge=5, le=120)
    iaf_hz: float | None = Field(default=None, ge=7.0, le=14.0)
    chronotype: str | None = None
    dosha: str | None = None
    experience_sessions: int = 0
    sound_sensitivity: float = Field(default=0.0, ge=0.0, le=1.0)
    has_epilepsy: bool = False
    has_pacemaker: bool = False
    has_heart_condition: bool = False
    is_pregnant: bool = False
    has_psychiatric_condition: bool = False


class ProfileUpdate(BaseModel):
    """Partial profile update; unknown keys are stored verbatim on the profile.

    The known personalisation fields are validated (types and safe ranges) so
    the stored profile only ever holds values the recommendation derivation can
    trust; any other key the client saves rides along untouched.
    """

    model_config = ConfigDict(extra="allow")

    intent: str | None = None
    age: int | None = Field(default=None, ge=5, le=120)
    iaf_hz: float | None = Field(default=None, ge=7.0, le=14.0)
    chronotype: str | None = None
    dosha: str | None = None
    experience_sessions: int | None = Field(default=None, ge=0)
    sound_sensitivity: float | None = Field(default=None, ge=0.0, le=1.0)
    has_epilepsy: bool | None = None
    has_pacemaker: bool | None = None
    has_heart_condition: bool | None = None
    is_pregnant: bool | None = None
    has_psychiatric_condition: bool | None = None
    preferences: dict[str, Any] | None = None


class ValidateRequest(BaseModel):
    """A carrier and beat pair to check; negative or non-finite frequencies are a 422."""

    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(ge=0.0)
    beat_hz: float = Field(ge=0.0)


class ContraindicationRequest(BaseModel):
    conditions: dict[str, bool]


class SubmitQuestionnaireRequest(BaseModel):
    """Personal answers attributed to the signed-in account, optionally linked to a session."""

    template_id: str
    responses: dict[str, object]
    session_id: str | None = None
    timing: Timing | None = None


def _questionnaire_response_payload(response: Any) -> dict[str, Any]:
    timing = response.timing.value if hasattr(response.timing, "value") else response.timing
    return {
        "id": response.id,
        "template_id": response.template_id,
        "session_id": response.session_id,
        "timing": timing,
        "responses": response.responses,
        "submitted_at": response.submitted_at,
        "user_id": response.user_id,
    }


@router.get("/profile")
def get_profile(
    user_id: str = Depends(get_current_user_id),
    store: UserPersonalizationStore = Depends(_suite),
) -> Any:
    """Return the stored personalisation profile, or the documented default."""
    return store.get_profile(user_id)


@router.patch("/profile")
def update_profile(
    req: ProfileUpdate,
    user_id: str = Depends(get_current_user_id),
    store: UserPersonalizationStore = Depends(_suite),
) -> Any:
    """Merge the given fields into the stored profile; return the post-state."""
    return store.update_profile(user_id, req.model_dump(exclude_unset=True))


# Stored intents with a matching evidence-based preset: the preset supplies the
# recommended protocol id, duration and the evidence grade for the reason line.
_INTENT_PRESET: dict[str, str] = {
    "relaxation": "perioperative_anxiety",
    "sleep": "sleep_induction",
    "meditation": "meditation",
    "focus": "focus_attention",
}


def _stored_user_profile(user_id: str, stored: dict[str, Any]) -> UserProfile:
    """Build the profile-builder input from the validated stored fields."""
    return UserProfile(
        user_id=user_id,
        age=stored.get("age"),
        iaf_hz=stored.get("iaf_hz"),
        chronotype=stored.get("chronotype"),
        dosha=stored.get("dosha"),
        experience_sessions=stored.get("experience_sessions") or 0,
        sound_sensitivity=stored.get("sound_sensitivity") or 0.0,
        has_epilepsy=bool(stored.get("has_epilepsy")),
        has_pacemaker=bool(stored.get("has_pacemaker")),
        has_heart_condition=bool(stored.get("has_heart_condition")),
        is_pregnant=bool(stored.get("is_pregnant")),
        has_psychiatric_condition=bool(stored.get("has_psychiatric_condition")),
    )


@router.get("/recommend")
def recommend(
    user_id: str = Depends(get_current_user_id),
    store: UserPersonalizationStore = Depends(_suite),
) -> Any:
    """Recommend session parameters derived from the stored profile.

    Without a stored profile the documented starter defaults are served. With
    one, the parameters come from the same research catalogue the personalize
    endpoint uses — intent picks the evidence preset (protocol and duration),
    the profile's IAF/dosha/experience/sensitivity shape beat, carrier and
    intensity, and the safety screening caps the result. The full derivation
    trail is returned in ``notes``; nothing is fabricated.
    """
    stored = store.load_profile(user_id)
    if stored is None:
        return {
            "user_id": user_id,
            "recommendations": [
                {"type": "protocol", "value": "hrv_coherence", "reason": "default"},
                {"type": "duration", "value": 30, "reason": "starter"},
            ],
        }

    intent = stored.get("intent") or "relaxation"
    preset_id = _INTENT_PRESET.get(intent)
    preset = EVIDENCE_PRESETS[preset_id] if preset_id is not None else None
    duration = preset.duration_min if preset is not None else SESSION_STANDARD
    profile = _stored_user_profile(user_id, stored)
    rp = ResonanceProfileBuilder().create_profile(profile, intent, duration)

    recommendations: list[dict[str, Any]] = [
        {
            "type": "protocol",
            "value": preset_id if preset_id is not None else intent,
            "reason": (
                f"{preset.description} (evidence: {preset.evidence.value})"
                if preset is not None
                else f"derived from stored intent '{intent}'"
            ),
        },
        {
            "type": "beat_hz",
            "value": round(rp.beat_hz, 2),
            "reason": (
                "IAF-relative targeting (Klimesch 1999)"
                if rp.iaf_hz is not None
                else f"population default for intent '{intent}'"
            ),
        },
        {
            "type": "carrier_hz",
            "value": round(rp.carrier_hz, 2),
            "reason": "optimal carrier for the target beat",
        },
        {
            "type": "duration",
            "value": duration,
            "reason": (
                f"evidence preset '{preset_id}'"
                if preset is not None
                else "standard session length"
            ),
        },
        {
            "type": "intensity",
            "value": round(rp.intensity, 2),
            "reason": "scaled for experience and sound sensitivity, capped by safety screening",
        },
        {
            "type": "noise",
            "value": rp.noise_type,
            "reason": "noise bed matched to the target band",
        },
    ]
    if rp.has_contraindications:
        recommendations.append(
            {
                "type": "safety",
                "value": "review_contraindications",
                "reason": "; ".join(rp.safety_notes),
            }
        )
    return {"user_id": user_id, "recommendations": recommendations, "notes": rp.calculation_notes}


@router.get("/preferences")
def get_preferences(
    user_id: str = Depends(get_current_user_id),
    store: UserPersonalizationStore = Depends(_suite),
) -> Any:
    """Return the user's stored sound/session preferences."""
    return {"user_id": user_id, "preferences": store.get_preferences(user_id)}


@router.post("/preferences")
def set_preferences(
    data: dict[str, Any],
    user_id: str = Depends(get_current_user_id),
    store: UserPersonalizationStore = Depends(_suite),
) -> Any:
    """Merge the given preference keys into the stored mapping; return the post-state."""
    return {"user_id": user_id, "preferences": store.set_preferences(user_id, data)}


@router.get("/contraindications")
async def get_contraindications() -> Any:
    """Return list of known contraindication types."""
    return [
        {"id": "epilepsy", "severity": "critical", "description": "Photosensitive epilepsy"},
        {"id": "pacemaker", "severity": "critical", "description": "Cardiac pacemaker"},
        {"id": "heart_condition", "severity": "high", "description": "Heart condition"},
        {"id": "pregnancy", "severity": "moderate", "description": "Pregnancy"},
        {"id": "psychiatric", "severity": "moderate", "description": "Psychiatric condition"},
    ]


@router.get("/validate")
def validate_user(
    user_id: str = Depends(get_current_user_id),
    store: UserPersonalizationStore = Depends(_suite),
) -> Any:
    """Validate the stored profile's contraindication flags for safe entrainment."""
    profile = store.get_profile(user_id)
    warnings: list[str] = []
    if profile.get("has_epilepsy"):
        warnings.append("Photosensitive epilepsy — avoid visual entrainment")
    if profile.get("has_pacemaker"):
        warnings.append("Pacemaker — avoid low-frequency protocols")
    return {"valid": not warnings, "warnings": warnings, "user_id": user_id}


@router.post("/personalize")
async def personalize(req: PersonalizeRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Personalise entrainment for the authenticated user."""
    user = UserProfile(
        user_id=user_id,
        age=req.age,
        iaf_hz=req.iaf_hz,
        chronotype=req.chronotype,
        dosha=req.dosha,
        experience_sessions=req.experience_sessions,
        sound_sensitivity=req.sound_sensitivity,
        has_epilepsy=req.has_epilepsy,
        has_pacemaker=req.has_pacemaker,
        has_heart_condition=req.has_heart_condition,
        is_pregnant=req.is_pregnant,
        has_psychiatric_condition=req.has_psychiatric_condition,
    )
    result = ResonanceProfileBuilder().create_profile(
        user, req.intent, req.duration_min, req.current_hour
    )
    return asdict(result)


@router.get("/research-presets")
async def list_research_presets() -> Any:
    return {k: asdict(v) for k, v in EVIDENCE_PRESETS.items()}


@router.get("/research-presets/{preset_id}")
async def get_research_preset(preset_id: str) -> Any:
    p = EVIDENCE_PRESETS.get(preset_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Not found")
    return asdict(p)


@router.post("/validate")
async def validate_params(req: ValidateRequest) -> Any:
    valid, warnings = validate_carrier_beat(req.carrier_hz, req.beat_hz)
    return {"valid": valid, "warnings": warnings}


@router.post("/contraindications")
async def check_contras(req: ContraindicationRequest) -> Any:
    safe, warnings = check_contraindications(req.conditions)
    return {"safe": safe, "warnings": warnings}


@router.get("/questionnaires")
def list_questionnaire_templates(
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    """List questionnaire templates without consulting personal history."""
    return [
        {"id": t.id, "name": t.name, "timing": t.timing.value, "question_count": len(t.questions)}
        for t in mgr.list_templates()
    ]


@router.get("/questionnaires/responses")
def list_questionnaire_responses(
    session_id: str | None = None,
    template_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    user_id: str = Depends(get_current_user_id),
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    """List only the caller's answers with an active biometric choice."""
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    responses = mgr.list_responses(
        session_id=session_id,
        user_id=user_id,
        template_id=template_id,
        limit=limit,
    )
    return {
        "count": len(responses),
        "responses": [_questionnaire_response_payload(r) for r in responses],
    }


@router.post("/questionnaires/submit", name="submit_questionnaire")
@router.post("/questionnaires/responses")
def submit_questionnaire_response(
    req: SubmitQuestionnaireRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    """Record answers for the signed-in account only after explicit biometric consent."""
    with response_lock(user_id):
        require_biometric_choice(user_id)
        ensure_orm_user(db, user_id)
        response = mgr.submit(
            template_id=req.template_id,
            responses=req.responses,
            session_id=req.session_id,
            user_id=user_id,
            timing=req.timing,
        )
    return _questionnaire_response_payload(response)


@router.get("/questionnaires/recommended-battery")
def recommended_questionnaire_battery(
    session_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    """Use the caller's recent answers to recommend a battery with biometric consent."""
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    return mgr.recommend_battery(user_id, session_id)


@router.get("/questionnaires/{template_id}")
def get_questionnaire(
    template_id: str, mgr: ORMQuestionnaireManager = Depends(_questionnaire)
) -> Any:
    """Return a single questionnaire template definition by template identifier."""
    t = mgr.get_template(template_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Not found")
    return {
        "id": t.id,
        "name": t.name,
        "timing": t.timing.value,
        "version": t.version,
        "questions": [asdict(q) for q in t.questions],
    }


@router.get("/questionnaires/responses/{session_id}")
def get_session_responses(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    # Scope to the caller's own responses — a foreign session_id filters down to an
    # empty list (no 404 existence oracle), mirroring list_questionnaire_responses.
    """Return the consenting caller's responses associated with a session."""
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    responses = mgr.list_responses(session_id=session_id, user_id=user_id)
    return [_questionnaire_response_payload(r) for r in responses]
