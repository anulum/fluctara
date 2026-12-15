# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Protocol Standalone Compatibility
"""Standalone-compatible adaptive protocol optimisation routes.

Exposes the adaptive protocol family — profile and insights retrieval,
protocol optimisation and custom generation, modality recommendation,
session recording, and profile export/import — used by the CCW standalone
client. The ``/api/v2/phase14`` URL prefix is retained as the client's
published API epoch; the module name describes the routed capability.

State is served through
:class:`~fluctara.intelligence.adaptive_persistence.PersistedAdaptive`
(persistence import deferred inside ``_persisted`` so importing this route
does not pull in the DB layer — contract covered by
``tests/unit/test_startup.py::test_adaptiveprotocolcompat_defers_db``), so a
user's learned profile, session history, and optimiser observations survive a
restart. Identity comes from the bearer token on every route, including
import — a body/path user_id cannot target another account.

Requests are validated before they reach the service (422): goals are the
optimiser's goal names; entrainment, coherence, comfort, rating and modality
scores are ratios (0–1) or percentages (0–100); the known session parameters stay
within the optimiser's bounds and an alpha peak within 5–15 Hz; a generated
protocol lasts at most 24 hours; an imported profile has the exported types and
ranges.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Self

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.intelligence.adaptive import OptimizationGoal
from fluctara.intelligence.adaptive_compat import (
    AdaptiveCompatibilityService,
    ResponsePattern,
    get_adaptive_service,
)
from fluctara.notifications.metadata_keys import nested_keys
from fluctara.privacy.biometric_routes import is_biometric_name
from fluctara.privacy.score_retention import has_readings, score_write

if TYPE_CHECKING:
    from fluctara.intelligence.adaptive_persistence import PersistedAdaptive

router = APIRouter(prefix="/api/v2/phase14", tags=["phase14"])


def _persisted(db: Session = Depends(get_db)) -> PersistedAdaptive:
    """Return the store-backed adaptive service for this request.

    The persistence import is deferred so importing this route does not pull in the
    DB layer.
    """
    from fluctara.intelligence.adaptive_persistence import PersistedAdaptive

    return PersistedAdaptive(get_adaptive_service(), db)


Score = Annotated[float, Field(ge=0.0, le=100.0)]
"""A session score as a ratio (0–1) or a percentage (above 1, up to 100)."""
Unit = Annotated[float, Field(ge=0.0, le=1.0)]
_BOUNDS = AdaptiveCompatibilityService.PARAMETER_BOUNDS


def _bounded(name: str) -> Any:
    """Return an optional finite field limited to the optimiser's bounds for ``name``."""
    low, high = _BOUNDS[name]
    return Field(default=None, ge=low, le=high)


class OptimizeRequest(BaseModel):
    """Protocol and optimisation goal of a parameter suggestion."""

    protocol_name: str
    goal: OptimizationGoal = OptimizationGoal.MAXIMIZE_ENTRAINMENT


class GenerateProtocolRequest(BaseModel):
    """Target state, length and goal of a generated protocol."""

    model_config = ConfigDict(allow_inf_nan=False)
    target_state: str
    duration_minutes: float = Field(gt=0, le=1440)
    goal: OptimizationGoal = OptimizationGoal.MAXIMIZE_ENTRAINMENT


class SessionParameters(BaseModel):
    """Parameters a session ran with; unknown keys are kept as sent unless named like a reading."""

    model_config = ConfigDict(allow_inf_nan=False, extra="allow")
    intensity: float | None = _bounded("intensity")
    ramp_duration: float | None = _bounded("ramp_duration")
    frequency_offset: float | None = _bounded("frequency_offset")
    adaptation_rate: float | None = _bounded("adaptation_rate")
    phase_duration_multiplier: float | None = _bounded("phase_duration_multiplier")
    alpha_peak: float | None = Field(default=None, ge=5.0, le=15.0)

    @model_validator(mode="after")
    def _settings_not_readings(self) -> Self:
        """Refuse an extra key named like a body reading, at any depth: parameters are settings."""
        if any(is_biometric_name(name) for name in nested_keys(self.model_extra)):
            raise ValueError("body readings are not session parameters")
        return self


class RecordSessionRequest(BaseModel):
    """Outcome of one completed session."""

    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str
    protocol_name: str
    duration_seconds: float = Field(gt=0)
    phases_completed: int = Field(ge=0)
    total_phases: int = Field(gt=0)
    peak_entrainment: Score
    average_entrainment: Score
    final_entrainment: Score
    peak_coherence: Score
    average_coherence: Score
    modality_scores: dict[str, Score]
    user_rating: Score | None = None
    user_comfort: Score | None = None
    parameters: SessionParameters = Field(default_factory=SessionParameters)

    @field_validator("modality_scores")
    @classmethod
    def _modalities_not_readings(cls, scores: dict[str, float]) -> dict[str, float]:
        """Refuse a modality named like a body reading: the scores rate the session's modalities."""
        if any(is_biometric_name(name) for name in scores):
            raise ValueError("body readings are not modality scores")
        return scores


class ProfileDocument(BaseModel):
    """An exported adaptive profile; every field is optional and ``user_id`` is ignored."""

    model_config = ConfigDict(allow_inf_nan=False, extra="ignore")
    user_id: str | None = None
    created_at: datetime | None = None
    response_pattern: ResponsePattern | None = None
    optimal_ramp_duration: float | None = _bounded("ramp_duration")
    intensity_preference: float | None = _bounded("intensity")
    frequency_sensitivity: float | None = Field(default=None, ge=0.0, le=2.0)
    modality_effectiveness: dict[str, Unit] | None = None
    morning_effectiveness: Unit | None = None
    afternoon_effectiveness: Unit | None = None
    evening_effectiveness: Unit | None = None
    adaptation_rate: float | None = _bounded("adaptation_rate")
    sessions_analyzed: int | None = Field(default=None, ge=0)
    individual_alpha_freq: float | None = Field(default=None, ge=5.0, le=15.0)


class ProfileImportRequest(BaseModel):
    """An export document; only its ``profile`` is imported."""

    model_config = ConfigDict(extra="ignore")
    profile: ProfileDocument | None = None

    def profile_data(self) -> dict[str, Any]:
        """Return the fields the document sets, JSON-shaped; empty when there is no profile."""
        if self.profile is None:
            return {}
        return self.profile.model_dump(mode="json", exclude_unset=True)


@router.get("/adaptive/profile/{path_user_id}")
def get_user_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    """Return the caller's adaptive profile."""
    del path_user_id
    return svc.get_profile_payload(user_id)


@router.get("/adaptive/insights/{path_user_id}")
def get_user_insights(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    """Return insights from the caller's session history."""
    del path_user_id
    return svc.get_user_insights(user_id)


@router.post("/adaptive/optimize")
def optimize_protocol(
    request: OptimizeRequest,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    """Suggest protocol parameters for the caller and goal."""
    return svc.optimize_protocol(
        user_id=user_id,
        protocol_name=request.protocol_name,
        goal=request.goal,
    )


@router.post("/adaptive/generate")
def generate_custom_protocol(
    request: GenerateProtocolRequest,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    """Generate a phased protocol for the caller's target state."""
    return svc.generate_custom_protocol(
        user_id=user_id,
        target_state=request.target_state,
        duration_minutes=request.duration_minutes,
        goal=request.goal,
    )


@router.get("/adaptive/recommend/{path_user_id}")
def recommend_modalities(
    path_user_id: str,
    target_state: str = "alpha",
    max_modalities: Annotated[
        int, Query(ge=1, le=len(AdaptiveCompatibilityService.DEFAULT_MODALITIES))
    ] = 4,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    """Rank modalities for the caller's target state."""
    del path_user_id
    return {
        "recommendations": svc.recommend_modalities(
            user_id=user_id,
            target_state=target_state,
            max_modalities=max_modalities,
        )
    }


@router.post("/adaptive/record-session")
def record_session(
    request: RecordSessionRequest,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    """Record a completed session for the caller."""
    payload = request.model_dump()
    payload["parameters"] = request.parameters.model_dump(exclude_none=True)
    with score_write(user_id, has_readings(payload)):
        return svc.record_session(user_id=user_id, **payload)


@router.get("/adaptive/export/{path_user_id}")
def export_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    """Export the caller's profile."""
    del path_user_id
    return svc.export_profile(user_id)


@router.post("/adaptive/import")
def import_profile(
    data: ProfileImportRequest,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, bool]:
    """Import a profile document onto the caller's account."""
    # The import lands on the token identity; a payload user_id cannot select
    # the target account (previously it did — an authenticated caller could
    # overwrite any user's learned profile by naming them in the payload).
    profile = data.profile_data()
    with score_write(user_id, has_readings(profile)):
        return {"success": svc.import_profile({"profile": profile}, owner=user_id)}
