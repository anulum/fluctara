# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Blueprint Generator
"""Session blueprint generator: staged blueprints, templates, outcomes, efficacy prediction."""

from __future__ import annotations

import sys
import uuid
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from fractions import Fraction
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin


class SessionGoal(StrEnum):
    """Name session goals, including the custom option without a built-in profile."""

    RELAXATION = "relaxation"
    FOCUS = "focus"
    SLEEP = "sleep"
    PAIN_RELIEF = "pain_relief"
    MEDITATION = "meditation"
    CREATIVITY = "creativity"
    RECOVERY = "recovery"
    CUSTOM = "custom"


class StageType(StrEnum):
    """Identify the stages used by the built-in session profiles."""

    WARMUP = "warmup"
    ENTRAINMENT = "entrainment"
    DEEPENING = "deepening"
    PLATEAU = "plateau"
    COOLDOWN = "cooldown"


class BlueprintStatus(StrEnum):
    """Name the lifecycle states used for session blueprints."""

    DRAFT = "draft"
    READY = "ready"
    ACTIVE = "active"
    COMPLETED = "completed"
    ARCHIVED = "archived"


@dataclass
class StageConfig:
    """Specify one stage in seconds, with frequency, intensity and modulation settings."""

    stage: str
    duration_seconds: int
    target_hz: float
    intensity: float
    carrier_hz: float = 200.0
    modulation: str = "binaural"


@dataclass
class SessionBlueprint:
    """Describe a generated session, its requested duration and ordered stages."""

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
    """Group reusable stages under a shared template name and goal."""

    template_id: str
    name: str
    goal: str
    stages: list[dict[str, Any]]
    description: str = ""
    created_at: str = ""


@dataclass
class OutcomeRecord:
    """Capture a session report with its completion flag and optional EVS score."""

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


# Goal -> (stage_type, percentage_of_total, target_hz, intensity)
_GOAL_STAGE_PROFILES: dict[str, list[tuple[str, int, float, float]]] = {
    "relaxation": [
        ("warmup", 10, 12.0, 0.3),
        ("entrainment", 25, 10.0, 0.6),
        ("deepening", 25, 8.0, 0.8),
        ("plateau", 30, 7.5, 0.7),
        ("cooldown", 10, 10.0, 0.3),
    ],
    "focus": [
        ("warmup", 10, 10.0, 0.3),
        ("entrainment", 25, 14.0, 0.7),
        ("deepening", 25, 18.0, 0.9),
        ("plateau", 30, 16.0, 0.8),
        ("cooldown", 10, 12.0, 0.4),
    ],
    "sleep": [
        ("warmup", 10, 10.0, 0.3),
        ("entrainment", 20, 6.0, 0.5),
        ("deepening", 30, 3.5, 0.7),
        ("plateau", 30, 2.0, 0.6),
        ("cooldown", 10, 1.5, 0.3),
    ],
    "pain_relief": [
        ("warmup", 10, 10.0, 0.3),
        ("entrainment", 25, 7.83, 0.6),  # Schumann resonance
        ("deepening", 25, 6.0, 0.8),
        ("plateau", 30, 5.0, 0.7),
        ("cooldown", 10, 8.0, 0.3),
    ],
    "meditation": [
        ("warmup", 10, 10.0, 0.3),
        ("entrainment", 20, 7.0, 0.6),
        ("deepening", 30, 5.5, 0.8),
        ("plateau", 30, 4.5, 0.7),
        ("cooldown", 10, 8.0, 0.3),
    ],
    "creativity": [
        ("warmup", 10, 10.0, 0.3),
        ("entrainment", 25, 8.0, 0.6),
        ("deepening", 25, 7.0, 0.8),
        ("plateau", 30, 40.0, 0.5),  # gamma burst
        ("cooldown", 10, 10.0, 0.3),
    ],
    "recovery": [
        ("warmup", 15, 10.0, 0.3),
        ("entrainment", 25, 6.0, 0.5),
        ("deepening", 20, 4.0, 0.7),
        ("plateau", 25, 3.0, 0.6),
        ("cooldown", 15, 8.0, 0.3),
    ],
}

_DEFAULT_DURATION = 1800  # 30 min


class InvalidDuration(ValueError):
    """A session duration or template weight cannot form a finite schedule."""


def _template_weights(stages: list[dict[str, Any]]) -> list[int | Fraction]:
    """Validate stored and incoming weights and preserve decimal ties exactly."""
    weights: list[int | Fraction] = []
    for stage in stages:
        weight = stage.get("duration_seconds", 1)
        if (
            isinstance(weight, bool)
            or not isinstance(weight, (int, float))
            or not 0 <= weight <= sys.float_info.max
        ):
            raise InvalidDuration("Stage durations must be finite nonnegative numbers")
        weights.append(weight if isinstance(weight, int) else Fraction(str(weight)))
    if not 0 < sum(weights) <= sys.float_info.max:
        raise InvalidDuration("Stage durations must have a positive finite sum")
    return weights


def _stage_lengths(seconds: int, weights: list[int | Fraction]) -> list[int]:
    """Round cumulative boundaries half up, so adjacent stages share one endpoint."""
    total = sum(weights)
    elapsed: int | Fraction = 0
    previous = 0
    lengths = []
    for weight in weights:
        elapsed += weight
        boundary = (2 * seconds * elapsed + total) // (2 * total)
        lengths.append(boundary - previous)
        previous = boundary
    return lengths


class BlueprintGenerator(PersistentEngineMixin):
    """Persistent blueprint generator: staged session blueprints, templates, outcomes.

    Blueprints and outcomes are per-user — the owner lives on the
    ``GenericStore.user_id`` column — while generation templates are shared
    (no owner). State persists through
    :class:`~fluctara.db.persistent.PersistentEngineMixin` (engine
    ``"protocolgen"``) so a generated blueprint, a template or a recorded
    outcome survives a restart or redeploy; the ``db=None`` fallback keeps
    everything in memory for tests and direct callers.
    """

    _engine_name = "protocolgen"

    def __init__(self, db: Session | None = None) -> None:
        """Bind stores to the supplied database session or keep them local to this instance."""
        self._init_persistent(db)

    def generate_blueprint(
        self,
        goal: str,
        duration_seconds: int = _DEFAULT_DURATION,
        user_id: str = "",
        template_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SessionBlueprint:
        """Generate and store a ready blueprint for the requested duration.

        A matching template supplies the goal and relative stage lengths. Otherwise
        the goal selects a built-in profile, with relaxation as the fallback. Only
        the profile path uses the supplied metadata. Stage boundaries round to
        the nearest second, with ties rounded up. For nonnegative weights with
        a positive sum, the stages span the entire requested duration.
        """
        if type(duration_seconds) is not int or not 0 < duration_seconds <= sys.float_info.max:
            raise InvalidDuration("Session duration must be a positive whole number of seconds")
        tpl = self._load("template", template_id) if template_id else None
        if tpl is not None:
            return self._blueprint_from_template(tpl, user_id, duration_seconds)

        profile = _GOAL_STAGE_PROFILES.get(goal, _GOAL_STAGE_PROFILES["relaxation"])
        stages = []
        lengths = _stage_lengths(duration_seconds, [stage[1] for stage in profile])
        for (stage_type, _, hz, intensity), dur in zip(profile, lengths, strict=True):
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
        self._store("blueprint", bid, asdict(bp), user_id=user_id)
        return bp

    def _blueprint_from_template(
        self,
        tpl: dict[str, Any],
        user_id: str,
        duration_seconds: int,
    ) -> SessionBlueprint:
        """Scale template stages by their duration weights, using one for a missing weight."""
        lengths = _stage_lengths(duration_seconds, _template_weights(tpl["stages"]))
        stages = [
            {**stage, "duration_seconds": length}
            for stage, length in zip(tpl["stages"], lengths, strict=True)
        ]

        bid = uuid.uuid4().hex[:16]
        bp = SessionBlueprint(
            blueprint_id=bid,
            goal=tpl["goal"],
            status=BlueprintStatus.READY.value,
            stages=stages,
            total_duration_seconds=duration_seconds,
            created_at=datetime.now(UTC).isoformat(),
            user_id=user_id,
            template_id=tpl["template_id"],
        )
        self._store("blueprint", bid, asdict(bp), user_id=user_id)
        return bp

    def get_blueprint(self, blueprint_id: str, owner: str | None = None) -> dict[str, Any] | None:
        """Return a blueprint, scoped to ``owner`` when supplied.

        A blueprint owned by another user folds into the same ``None`` a missing
        id returns, so a foreign caller cannot read another tenant's blueprint
        nor tell it apart from a non-existent one. ``owner=None`` keeps the
        unscoped legacy path (direct/unit callers).
        """
        if owner is not None:
            return self._load_owned("blueprint", blueprint_id, owner)
        return self._load("blueprint", blueprint_id)

    def list_blueprints(self, user_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        """List newest blueprints first, filtering by user when the ID is nonempty."""
        items = self._list_entities("blueprint", user_id=user_id or None, limit=1_000_000)
        items.sort(key=lambda b: b["created_at"], reverse=True)
        return items[:limit]

    def update_status(
        self, blueprint_id: str, status: str, owner: str | None = None
    ) -> dict[str, Any] | None:
        """Set a blueprint's status, mutation-scoped to ``owner`` when supplied.

        A foreign owner folds into the same ``None`` a missing id returns, so no
        tenant can mutate another's blueprint. ``owner=None`` keeps the unscoped
        legacy path. The read-modify-write runs under the mixin's per-key lock.
        """

        def _set_status(data: dict[str, Any]) -> dict[str, Any] | None:
            """Leave the record untouched if a supplied owner differs from its user."""
            if owner is not None and data.get("user_id") != owner:
                return None
            data["status"] = status
            return data

        return self._mutate("blueprint", blueprint_id, _set_status)

    def create_template(
        self,
        name: str,
        goal: str,
        stages: list[dict[str, Any]],
        description: str = "",
    ) -> GenerationTemplate:
        """Store a shared template whose stage durations serve as relative weights."""
        _template_weights(stages)
        tid = uuid.uuid4().hex[:12]
        tpl = GenerationTemplate(
            template_id=tid,
            name=name,
            goal=goal,
            stages=stages,
            description=description,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._store("template", tid, asdict(tpl))
        return tpl

    def list_templates(self, goal: str | None = None) -> list[dict[str, Any]]:
        """List shared templates oldest first, optionally matching a nonempty goal."""
        items = self._list_entities("template", limit=1_000_000)
        items.sort(key=lambda t: t["created_at"])
        if goal:
            items = [t for t in items if t["goal"] == goal]
        return items

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        """Return a shared template by ID, or ``None`` if it is absent."""
        return self._load("template", template_id)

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
        """Save the report for ``user_id`` and return its outcome record.

        When supplied, ``owner`` scopes the lookup used to copy the blueprint goal.
        An absent or inaccessible blueprint yields the goal ``unknown`` while the
        report itself is still recorded.
        """
        bp = (
            self._load_owned("blueprint", blueprint_id, owner)
            if owner is not None
            else self._load("blueprint", blueprint_id)
        )
        goal = bp["goal"] if bp else "unknown"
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
        self._store("outcome", oid, asdict(rec), user_id=user_id)
        return rec

    def list_outcomes(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """List newest reports first, filtering by user when the ID is nonempty."""
        items = self._list_entities("outcome", user_id=user_id or None, limit=1_000_000)
        items.sort(key=lambda o: o["recorded_at"], reverse=True)
        return items[:limit]

    def predict_efficacy(self, goal: str, user_id: str = "") -> dict[str, Any]:
        """Average completed self-reports for this goal and an optional nonempty user ID.

        With no matching reports the score defaults to 5.0. Confidence is the
        sample count divided by 20 and capped at one. It measures sample volume
        and carries no statistical confidence guarantee.
        """
        return self._score_goals([goal], user_id)[0]

    def _reports(self, user_id: str) -> Iterator[dict[str, Any]]:
        """Read one account's outcome payloads in batches, or all for unscoped callers."""
        if self._db is None:
            yield from self._list_entities("outcome", user_id=user_id or None, limit=None)
            return

        statement = select(GenericStore.data_json).where(
            GenericStore.engine == self._engine_name, GenericStore.entity_type == "outcome"
        )
        if user_id:
            statement = statement.where(GenericStore.user_id == user_id)
        statement = statement.order_by(GenericStore.created_at.desc()).execution_options(
            yield_per=256
        )
        for payload in self._db.scalars(statement):
            yield self._decode_payload(payload)

    def _score_goals(self, goals: list[str], user_id: str) -> list[dict[str, Any]]:
        """Group completed scores from one history read, retaining catalogue order for ties."""
        groups: dict[str, list[float]] = {goal: [] for goal in goals}
        for report in self._reports(user_id):
            goal = report["goal"]
            if goal in groups and report["completed"]:
                groups[goal].append(report["self_report_score"])

        return [
            {
                "goal": goal,
                "predicted_score": round(sum(scores) / len(scores), 2) if scores else 5.0,
                "confidence": round(min(1.0, len(scores) / 20.0), 2),
                "sample_size": len(scores),
            }
            for goal, scores in groups.items()
        ]

    def recommend_goals(self, user_id: str) -> list[dict[str, Any]]:
        """Rank the non-custom goals using a single read of completed self-reports."""
        goals = [goal.value for goal in SessionGoal if goal != SessionGoal.CUSTOM]
        recs = self._score_goals(goals, user_id)
        recs.sort(key=lambda r: r["predicted_score"], reverse=True)
        return recs

    def available_goals(self) -> list[dict[str, Any]]:
        """Return each goal and its built-in stage count, including zero for custom."""
        return [
            {"goal": g.value, "stages": len(_GOAL_STAGE_PROFILES.get(g.value, []))}
            for g in SessionGoal
        ]
