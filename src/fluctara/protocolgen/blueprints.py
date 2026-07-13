# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Blueprint Generator
"""Session blueprint generator: staged blueprints, templates, outcomes, efficacy prediction."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class SessionGoal(StrEnum):
    RELAXATION = "relaxation"
    FOCUS = "focus"
    SLEEP = "sleep"
    PAIN_RELIEF = "pain_relief"
    MEDITATION = "meditation"
    CREATIVITY = "creativity"
    RECOVERY = "recovery"
    CUSTOM = "custom"


class StageType(StrEnum):
    WARMUP = "warmup"
    ENTRAINMENT = "entrainment"
    DEEPENING = "deepening"
    PLATEAU = "plateau"
    COOLDOWN = "cooldown"


class BlueprintStatus(StrEnum):
    DRAFT = "draft"
    READY = "ready"
    ACTIVE = "active"
    COMPLETED = "completed"
    ARCHIVED = "archived"


@dataclass
class StageConfig:
    stage: str
    duration_seconds: int
    target_hz: float
    intensity: float
    carrier_hz: float = 200.0
    modulation: str = "binaural"


@dataclass
class SessionBlueprint:
    blueprint_id: str
    goal: str
    status: str
    stages: list[dict[str, Any]] = field(default_factory=list)
    total_duration_seconds: int = 0
    created_at: str = ""
    user_id: str = ""
    template_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class GenerationTemplate:
    template_id: str
    name: str
    goal: str
    stages: list[dict[str, Any]]
    description: str = ""
    created_at: str = ""


@dataclass
class OutcomeRecord:
    outcome_id: str
    blueprint_id: str
    user_id: str
    goal: str
    completed: bool
    self_report_score: float
    evs_score: float | None = None
    duration_actual: int = 0
    recorded_at: str = ""
    notes: str = ""


# Goal -> (stage_type, fraction_of_total, target_hz, intensity)
_GOAL_STAGE_PROFILES: dict[str, list[tuple[str, float, float, float]]] = {
    "relaxation": [
        ("warmup", 0.10, 12.0, 0.3),
        ("entrainment", 0.25, 10.0, 0.6),
        ("deepening", 0.25, 8.0, 0.8),
        ("plateau", 0.30, 7.5, 0.7),
        ("cooldown", 0.10, 10.0, 0.3),
    ],
    "focus": [
        ("warmup", 0.10, 10.0, 0.3),
        ("entrainment", 0.25, 14.0, 0.7),
        ("deepening", 0.25, 18.0, 0.9),
        ("plateau", 0.30, 16.0, 0.8),
        ("cooldown", 0.10, 12.0, 0.4),
    ],
    "sleep": [
        ("warmup", 0.10, 10.0, 0.3),
        ("entrainment", 0.20, 6.0, 0.5),
        ("deepening", 0.30, 3.5, 0.7),
        ("plateau", 0.30, 2.0, 0.6),
        ("cooldown", 0.10, 1.5, 0.3),
    ],
    "pain_relief": [
        ("warmup", 0.10, 10.0, 0.3),
        ("entrainment", 0.25, 7.83, 0.6),  # Schumann resonance
        ("deepening", 0.25, 6.0, 0.8),
        ("plateau", 0.30, 5.0, 0.7),
        ("cooldown", 0.10, 8.0, 0.3),
    ],
    "meditation": [
        ("warmup", 0.10, 10.0, 0.3),
        ("entrainment", 0.20, 7.0, 0.6),
        ("deepening", 0.30, 5.5, 0.8),
        ("plateau", 0.30, 4.5, 0.7),
        ("cooldown", 0.10, 8.0, 0.3),
    ],
    "creativity": [
        ("warmup", 0.10, 10.0, 0.3),
        ("entrainment", 0.25, 8.0, 0.6),
        ("deepening", 0.25, 7.0, 0.8),
        ("plateau", 0.30, 40.0, 0.5),  # gamma burst
        ("cooldown", 0.10, 10.0, 0.3),
    ],
    "recovery": [
        ("warmup", 0.15, 10.0, 0.3),
        ("entrainment", 0.25, 6.0, 0.5),
        ("deepening", 0.20, 4.0, 0.7),
        ("plateau", 0.25, 3.0, 0.6),
        ("cooldown", 0.15, 8.0, 0.3),
    ],
}

_DEFAULT_DURATION = 1800  # 30 min


class BlueprintGenerator:
    """In-memory blueprint generator: staged session blueprints, templates, outcomes."""

    def __init__(self) -> None:
        self._blueprints: dict[str, SessionBlueprint] = {}
        self._templates: dict[str, GenerationTemplate] = {}
        self._outcomes: dict[str, OutcomeRecord] = {}

    def generate_blueprint(
        self,
        goal: str,
        duration_seconds: int = _DEFAULT_DURATION,
        user_id: str = "",
        template_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SessionBlueprint:
        if template_id and template_id in self._templates:
            return self._blueprint_from_template(template_id, user_id, duration_seconds)

        profile = _GOAL_STAGE_PROFILES.get(goal, _GOAL_STAGE_PROFILES["relaxation"])
        stages = []
        for stage_type, frac, hz, intensity in profile:
            dur = int(duration_seconds * frac)
            stages.append(
                asdict(
                    StageConfig(
                        stage=stage_type,
                        duration_seconds=dur,
                        target_hz=hz,
                        intensity=intensity,
                    )
                )
            )

        bid = uuid.uuid4().hex[:16]
        bp = SessionBlueprint(
            blueprint_id=bid,
            goal=goal,
            status=BlueprintStatus.READY.value,
            stages=stages,
            total_duration_seconds=duration_seconds,
            created_at=datetime.now(UTC).isoformat(),
            user_id=user_id,
            template_id=template_id,
            metadata=metadata or {},
        )
        self._blueprints[bid] = bp
        return bp

    def _blueprint_from_template(
        self,
        template_id: str,
        user_id: str,
        duration_seconds: int,
    ) -> SessionBlueprint:
        tpl = self._templates[template_id]
        total_frac = sum(s.get("duration_seconds", 1) for s in tpl.stages) or 1
        stages = []
        for s in tpl.stages:
            ratio = s.get("duration_seconds", 1) / total_frac
            stages.append({**s, "duration_seconds": int(duration_seconds * ratio)})

        bid = uuid.uuid4().hex[:16]
        bp = SessionBlueprint(
            blueprint_id=bid,
            goal=tpl.goal,
            status=BlueprintStatus.READY.value,
            stages=stages,
            total_duration_seconds=duration_seconds,
            created_at=datetime.now(UTC).isoformat(),
            user_id=user_id,
            template_id=template_id,
        )
        self._blueprints[bid] = bp
        return bp

    def get_blueprint(self, blueprint_id: str, owner: str | None = None) -> dict[str, Any] | None:
        """Return a blueprint, scoped to ``owner`` when supplied.

        A blueprint owned by another user folds into the same ``None`` a missing
        id returns, so a foreign caller cannot read another tenant's blueprint
        nor tell it apart from a non-existent one. ``owner=None`` keeps the
        unscoped legacy path (direct/unit callers).
        """
        bp = self._blueprints.get(blueprint_id)
        if bp is None or (owner is not None and bp.user_id != owner):
            return None
        return asdict(bp)

    def list_blueprints(self, user_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        items = list(self._blueprints.values())
        if user_id:
            items = [b for b in items if b.user_id == user_id]
        items.sort(key=lambda b: b.created_at, reverse=True)
        return [asdict(b) for b in items[:limit]]

    def update_status(
        self, blueprint_id: str, status: str, owner: str | None = None
    ) -> dict[str, Any] | None:
        """Set a blueprint's status, mutation-scoped to ``owner`` when supplied.

        A foreign owner folds into the same ``None`` a missing id returns, so no
        tenant can mutate another's blueprint. ``owner=None`` keeps the unscoped
        legacy path.
        """
        bp = self._blueprints.get(blueprint_id)
        if bp is None or (owner is not None and bp.user_id != owner):
            return None
        bp.status = status
        return asdict(bp)

    def create_template(
        self,
        name: str,
        goal: str,
        stages: list[dict[str, Any]],
        description: str = "",
    ) -> GenerationTemplate:
        tid = uuid.uuid4().hex[:12]
        tpl = GenerationTemplate(
            template_id=tid,
            name=name,
            goal=goal,
            stages=stages,
            description=description,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._templates[tid] = tpl
        return tpl

    def list_templates(self, goal: str | None = None) -> list[dict[str, Any]]:
        items = list(self._templates.values())
        if goal:
            items = [t for t in items if t.goal == goal]
        return [asdict(t) for t in items]

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        t = self._templates.get(template_id)
        return asdict(t) if t else None

    def record_outcome(
        self,
        blueprint_id: str,
        user_id: str,
        completed: bool,
        self_report_score: float,
        evs_score: float | None = None,
        duration_actual: int = 0,
        notes: str = "",
        owner: str | None = None,
    ) -> OutcomeRecord:
        # Scope the blueprint lookup to ``owner`` so recording an outcome against
        # another tenant's blueprint id cannot read back its goal (nor probe its
        # existence): a foreign id reads as "unknown", exactly like a missing one.
        bp = self._blueprints.get(blueprint_id)
        if owner is not None and bp is not None and bp.user_id != owner:
            bp = None
        goal = bp.goal if bp else "unknown"
        oid = uuid.uuid4().hex[:16]
        rec = OutcomeRecord(
            outcome_id=oid,
            blueprint_id=blueprint_id,
            user_id=user_id,
            goal=goal,
            completed=completed,
            self_report_score=self_report_score,
            evs_score=evs_score,
            duration_actual=duration_actual,
            recorded_at=datetime.now(UTC).isoformat(),
            notes=notes,
        )
        self._outcomes[oid] = rec
        return rec

    def list_outcomes(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        items = list(self._outcomes.values())
        if user_id:
            items = [o for o in items if o.user_id == user_id]
        items.sort(key=lambda o: o.recorded_at, reverse=True)
        return [asdict(o) for o in items[:limit]]

    def predict_efficacy(self, goal: str, user_id: str = "") -> dict[str, Any]:
        """Estimate session efficacy from past outcomes for this goal/user."""
        relevant = [
            o
            for o in self._outcomes.values()
            if o.goal == goal and o.completed and (not user_id or o.user_id == user_id)
        ]
        if not relevant:
            return {"goal": goal, "predicted_score": 5.0, "confidence": 0.0, "sample_size": 0}

        scores = [o.self_report_score for o in relevant]
        avg = sum(scores) / len(scores)
        confidence = min(1.0, len(scores) / 20.0)
        return {
            "goal": goal,
            "predicted_score": round(avg, 2),
            "confidence": round(confidence, 2),
            "sample_size": len(scores),
        }

    def recommend_goals(self, user_id: str) -> list[dict[str, Any]]:
        """Rank goals by predicted efficacy for this user."""
        recs = []
        for goal in SessionGoal:
            if goal == SessionGoal.CUSTOM:
                continue
            pred = self.predict_efficacy(goal.value, user_id)
            recs.append(pred)
        recs.sort(key=lambda r: r["predicted_score"], reverse=True)
        return recs

    def available_goals(self) -> list[dict[str, Any]]:
        return [
            {"goal": g.value, "stages": len(_GOAL_STAGE_PROFILES.get(g.value, []))}
            for g in SessionGoal
        ]
