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

from dataclasses import asdict, dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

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
    ABSOLUTE_CONTRAINDICATIONS,
    EVIDENCE_PRESETS,
    RELATIVE_CONTRAINDICATIONS,
    SESSION_STANDARD,
    check_contraindications,
    validate_carrier_beat,
)
from fluctara.platform.orm_identity import ensure_orm_user
from fluctara.privacy.registry import ProcessingAction
from fluctara.privacy.score_retention import has_readings, score_write

router = APIRouter(prefix="/api/v1/personalization", tags=["personalization"])


def _suite(db: Session = Depends(get_db)) -> UserPersonalizationStore:
    """Bind profile operations to the request transaction."""
    return UserPersonalizationStore(db=db)


def _questionnaire(db: Session = Depends(get_db)) -> ORMQuestionnaireManager:
    """Use the request database for questionnaire history."""
    return ORMQuestionnaireManager(db)


class PersonalizeRequest(BaseModel):
    """Session preferences and explicit condition flags for a one-off calculation."""

    intent: str = "relaxation"
    duration_min: float = Field(default=30.0, ge=5.0, le=120.0)
    current_hour: int | None = Field(default=None, ge=0, le=23)
    age: int | None = Field(default=None, ge=5, le=120)
    iaf_hz: float | None = Field(default=None, ge=7.0, le=14.0)
    chronotype: str | None = None
    dosha: str | None = None
    experience_sessions: int = 0
    sound_sensitivity: float = Field(default=0.0, ge=0.0, le=1.0)
    has_epilepsy: StrictBool = False
    has_pacemaker: StrictBool = False
    has_heart_condition: StrictBool = False
    is_pregnant: StrictBool = False
    has_psychiatric_condition: StrictBool = False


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
    has_epilepsy: StrictBool | None = None
    has_pacemaker: StrictBool | None = None
    has_heart_condition: StrictBool | None = None
    is_pregnant: StrictBool | None = None
    has_psychiatric_condition: StrictBool | None = None
    preferences: dict[str, Any] | None = None


class ValidateRequest(BaseModel):
    """A carrier and beat pair to check; negative or non-finite frequencies are a 422."""

    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(ge=0.0)
    beat_hz: float = Field(ge=0.0)


@dataclass(frozen=True)
class _Condition:
    """Link each public identifier to the profile field and its review message."""

    key: str
    field: str
    severity: str
    label: str
    warning: str


_CONDITIONS = (
    _Condition(
        "epilepsy",
        "has_epilepsy",
        "critical",
        "Photosensitive epilepsy",
        "Photosensitive epilepsy — avoid visual entrainment",
    ),
    _Condition(
        "pacemaker",
        "has_pacemaker",
        "critical",
        "Cardiac pacemaker",
        "Pacemaker — avoid low-frequency protocols",
    ),
    _Condition(
        "heart_condition",
        "has_heart_condition",
        "high",
        "Heart condition",
        "Heart condition — review required",
    ),
    _Condition("pregnancy", "is_pregnant", "moderate", "Pregnancy", "Pregnancy — review required"),
    _Condition(
        "psychiatric",
        "has_psychiatric_condition",
        "moderate",
        "Psychiatric condition",
        "Psychiatric condition — review required",
    ),
)
_ALIASES = {"pacemaker": "cardiac_pacemaker", "psychiatric": "psychiatric_disorder"}
_SCREEN_KEYS = (
    {row.key for row in _CONDITIONS}
    | set(ABSOLUTE_CONTRAINDICATIONS)
    | set(RELATIVE_CONTRAINDICATIONS)
)


class ContraindicationRequest(BaseModel):
    """Screen public catalogue IDs or research keys supplied as JSON booleans."""

    model_config = ConfigDict(extra="forbid")
    conditions: dict[str, StrictBool] = Field(
        json_schema_extra={"propertyNames": {"enum": [*sorted(_SCREEN_KEYS)]}}
    )

    @field_validator("conditions")
    @classmethod
    def known_conditions(cls, flags: dict[str, bool]) -> dict[str, bool]:
        """Reject unknown labels before a misspelling can yield a clean screen."""
        if flags.keys() - _SCREEN_KEYS:
            raise ValueError("Unknown condition identifier")
        return flags


class SubmitQuestionnaireRequest(BaseModel):
    """Personal answers attributed to the signed-in account, optionally linked to a session."""

    template_id: str
    responses: dict[str, object]
    session_id: str | None = None
    timing: Timing | None = None


def _questionnaire_response_payload(response: Any) -> dict[str, Any]:
    """Return a stable timing label for recorded questionnaire answers."""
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
    changes = req.model_dump(exclude_unset=True)
    with score_write(user_id, has_readings(changes)):
        return store.update_profile(user_id, changes)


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
    if rp.safety_notes:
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
    with score_write(user_id, has_readings(data)):
        return {"user_id": user_id, "preferences": store.set_preferences(user_id, data)}


@router.get("/contraindications")
async def get_contraindications() -> Any:
    """Return list of known contraindication types."""
    return [
        {"id": row.key, "severity": row.severity, "description": row.label} for row in _CONDITIONS
    ]


@router.get("/validate")
def validate_user(
    user_id: str = Depends(get_current_user_id),
    store: UserPersonalizationStore = Depends(_suite),
) -> Any:
    """Validate the stored profile's contraindication flags for safe entrainment."""
    profile = store.get_profile(user_id)
    warnings = [row.warning for row in _CONDITIONS if profile.get(row.field)]
    return {"valid": not warnings, "warnings": warnings, "user_id": user_id}


@router.post("/personalize")
async def personalize(req: PersonalizeRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Personalise entrainment for the authenticated user."""
    if req.iaf_hz is not None:
        require_biometric_choice(user_id)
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
    """List the full research catalogue keyed by preset ID."""
    return {k: asdict(v) for k, v in EVIDENCE_PRESETS.items()}


@router.get("/research-presets/{preset_id}")
async def get_research_preset(preset_id: str) -> Any:
    """Resolve a case-sensitive preset ID or return 404."""
    p = EVIDENCE_PRESETS.get(preset_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Not found")
    return asdict(p)


@router.post("/validate")
async def validate_params(req: ValidateRequest) -> Any:
    """Check a frequency pair independently of the saved profile."""
    valid, warnings = validate_carrier_beat(req.carrier_hz, req.beat_hz)
    return {"valid": valid, "warnings": warnings}


@router.post("/contraindications")
async def check_contras(req: ContraindicationRequest) -> Any:
    """Accept either spelling of a condition and retain every positive flag."""
    active = {_ALIASES.get(key, key): True for key, enabled in req.conditions.items() if enabled}
    safe, warnings = check_contraindications(active)
    # The research screen emits the first absolute warning or all relative
    # warnings in catalogue order. Keep each explanation tied to its key.
    catalogue = RELATIVE_CONTRAINDICATIONS if safe else ABSOLUTE_CONTRAINDICATIONS
    keys = [key for key in catalogue if key in active]
    labelled = [
        f"{message} ({key})" for key, message in zip(keys[: len(warnings)], warnings, strict=True)
    ]
    # Photosensitivity alone does not identify an active seizure disorder.
    review = [
        row.warning
        for row in _CONDITIONS
        if row.key in active
        and row.key not in ABSOLUTE_CONTRAINDICATIONS
        and row.key not in RELATIVE_CONTRAINDICATIONS
    ]
    return {"safe": safe and not review, "warnings": labelled + review}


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
