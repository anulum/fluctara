# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive-compatibility persistence
"""Durable per-user persistence for the adaptive-compatibility service.

The :class:`~fluctara.intelligence.adaptive_compat.AdaptiveCompatibilityService`
learns three things per user, all in process memory: a
:class:`~fluctara.intelligence.adaptive_compat.UserProfile` (EMA-updated
modality effectiveness, intensity preference, time-of-day response, IAF), the
session history the insights and optimisation endpoints aggregate over, and one
Bayesian optimiser per (protocol, goal) fed one observation per recorded
session. A restart wiped all three, so every deploy cold-started months of
personalisation.

This module records the two durable mutations to the shared ``GenericStore``
under engine ``"intelligence_adaptive"`` and replays them on first access after
a restart. One ``profile`` row per user carries the raw (unrounded) profile
snapshot; one ``record`` row per recorded session carries the serialised
session record together with the optimiser-parameter snapshot that was resolved
for it at record time. The snapshot matters: the parameters fed to the
optimisers default from the profile *as it stood after that record's update*,
so recomputing them later against a drifted profile would corrupt the replay —
persisting them with the record makes the rebuild exact. Scores are not stored;
they are a pure function of the record and are recomputed per goal on replay.

:class:`PersistedAdaptive` composes the process-global service with a
per-request store: hydrate-if-absent on first touch, write-back after a
recorded session or a profile import. Plain reads never write — a default
profile is reconstructible and not worth a row.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.intelligence.adaptive import OptimizationGoal
from fluctara.intelligence.adaptive_compat import (
    AdaptiveCompatibilityService,
    AdaptiveSessionRecord,
    ResponsePattern,
    UserProfile,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class AdaptiveCompatStore(PersistentEngineMixin):
    """ORM persistence of adaptive-compat state (engine ``"intelligence_adaptive"``).

    Two owner-scoped entities per user: a ``profile`` row keyed by user id (the
    learned :class:`UserProfile`, raw unrounded values), and one ``record`` row
    per recorded session under a fresh id (the serialised
    :class:`AdaptiveSessionRecord` plus its resolved optimiser parameters). The
    owner sits on the store's ``user_id`` column, so a load scoped to a foreign
    owner returns nothing.
    """

    _engine_name = "intelligence_adaptive"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind the store to ``db``, or keep profiles in memory without one."""
        self._init_persistent(db)

    @staticmethod
    def _encode_profile(profile: UserProfile) -> dict[str, Any]:
        return {
            "user_id": profile.user_id,
            "created_at": profile.created_at.isoformat(),
            "updated_at": profile.updated_at.isoformat(),
            "response_pattern": profile.response_pattern.value,
            "optimal_ramp_duration": profile.optimal_ramp_duration,
            "intensity_preference": profile.intensity_preference,
            "frequency_sensitivity": profile.frequency_sensitivity,
            "modality_effectiveness": dict(profile.modality_effectiveness),
            "period_zone": profile.period_zone,
            "morning_effectiveness": profile.morning_effectiveness,
            "afternoon_effectiveness": profile.afternoon_effectiveness,
            "evening_effectiveness": profile.evening_effectiveness,
            "adaptation_rate": profile.adaptation_rate,
            "sessions_analyzed": profile.sessions_analyzed,
            "individual_alpha_freq": profile.individual_alpha_freq,
        }

    @staticmethod
    def _decode_profile(data: dict[str, Any], owner: str) -> UserProfile:
        # Re-stamp the query owner rather than trusting the stored blob's
        # user_id: the write path always stamps owner, so they can only
        # diverge if a row is tampered with out-of-band — fail towards the
        # authenticated owner (defence-in-depth, second-eye suggestion).
        return UserProfile(
            user_id=owner,
            created_at=datetime.fromisoformat(str(data["created_at"])),
            updated_at=datetime.fromisoformat(str(data["updated_at"])),
            response_pattern=ResponsePattern(data["response_pattern"]),
            optimal_ramp_duration=float(data["optimal_ramp_duration"]),
            intensity_preference=float(data["intensity_preference"]),
            frequency_sensitivity=float(data["frequency_sensitivity"]),
            modality_effectiveness={
                key: float(value) for key, value in dict(data["modality_effectiveness"]).items()
            },
            period_zone=str(data.get("period_zone", "UTC")),
            morning_effectiveness=float(data["morning_effectiveness"]),
            afternoon_effectiveness=float(data["afternoon_effectiveness"]),
            evening_effectiveness=float(data["evening_effectiveness"]),
            adaptation_rate=float(data["adaptation_rate"]),
            sessions_analyzed=int(data["sessions_analyzed"]),
            individual_alpha_freq=(
                None
                if data["individual_alpha_freq"] is None
                else float(data["individual_alpha_freq"])
            ),
        )

    @staticmethod
    def _encode_record(
        record: AdaptiveSessionRecord, optimizer_params: dict[str, float]
    ) -> dict[str, Any]:
        return {
            "session_id": record.session_id,
            "user_id": record.user_id,
            "timestamp": record.timestamp.isoformat(),
            "protocol_name": record.protocol_name,
            "duration_seconds": record.duration_seconds,
            "phases_completed": record.phases_completed,
            "total_phases": record.total_phases,
            "peak_entrainment": record.peak_entrainment,
            "average_entrainment": record.average_entrainment,
            "final_entrainment": record.final_entrainment,
            "peak_coherence": record.peak_coherence,
            "average_coherence": record.average_coherence,
            "modality_scores": dict(record.modality_scores),
            "user_rating": record.user_rating,
            "user_comfort": record.user_comfort,
            "parameters": dict(record.parameters),
            "optimizer_params": dict(optimizer_params),
        }

    @staticmethod
    def _decode_record(
        data: dict[str, Any],
    ) -> tuple[AdaptiveSessionRecord, dict[str, float]]:
        record = AdaptiveSessionRecord(
            session_id=str(data["session_id"]),
            user_id=str(data["user_id"]),
            timestamp=datetime.fromisoformat(str(data["timestamp"])),
            protocol_name=str(data["protocol_name"]),
            duration_seconds=float(data["duration_seconds"]),
            phases_completed=int(data["phases_completed"]),
            total_phases=int(data["total_phases"]),
            peak_entrainment=float(data["peak_entrainment"]),
            average_entrainment=float(data["average_entrainment"]),
            final_entrainment=float(data["final_entrainment"]),
            peak_coherence=float(data["peak_coherence"]),
            average_coherence=float(data["average_coherence"]),
            modality_scores={
                key: float(value) for key, value in dict(data["modality_scores"]).items()
            },
            user_rating=(None if data["user_rating"] is None else float(data["user_rating"])),
            user_comfort=(None if data["user_comfort"] is None else float(data["user_comfort"])),
            parameters=dict(data["parameters"]),
        )
        params = {key: float(value) for key, value in dict(data["optimizer_params"]).items()}
        return record, params

    def save_profile(self, profile: UserProfile) -> None:
        """Upsert one profile snapshot under its user id, owned by that user."""
        self._store(
            "profile", profile.user_id, self._encode_profile(profile), user_id=profile.user_id
        )

    def load_profile(self, user_id: str) -> UserProfile | None:
        """Return the owner's persisted profile, or ``None`` if absent/foreign-owned."""
        data = self._load_owned("profile", user_id, user_id)
        if data is None:
            return None
        return self._decode_profile(data, user_id)

    def append_record(
        self, record: AdaptiveSessionRecord, optimizer_params: dict[str, float]
    ) -> None:
        """Persist one recorded session with its resolved optimiser parameters."""
        record_id = f"rec_{uuid.uuid4().hex[:16]}"
        self._store(
            "record",
            record_id,
            self._encode_record(record, optimizer_params),
            user_id=record.user_id,
        )

    def records_of(
        self, user_id: str, limit: int = 10_000
    ) -> list[tuple[AdaptiveSessionRecord, dict[str, float]]]:
        """Return the owner's recorded sessions, oldest-first for replay (capped at ``limit``)."""
        rows = self._list_entities("record", user_id=user_id, limit=limit)
        entries = [self._decode_record(row) for row in rows]
        entries.sort(key=lambda entry: entry[0].timestamp)
        return entries


class PersistedAdaptive:
    """Adaptive-compatibility lifecycle backed by :class:`AdaptiveCompatStore`.

    Wraps the process-global service with a per-request store, so a user's
    learned state hydrates from the database on first touch after a restart and
    the two durable mutations — recording a session and importing a profile —
    write back. A hydrate installs the profile snapshot and replays every
    stored (record, parameter-snapshot) pair into the per-(protocol, goal)
    optimisers; reads on a user with no stored state fall through to the
    service's default-profile behaviour unchanged.
    """

    def __init__(self, service: AdaptiveCompatibilityService, db: Session | None) -> None:
        """Wrap ``service`` with a store bound to this request's ``db``."""
        self._service = service
        self._store = AdaptiveCompatStore(db)

    def _hydrate(self, user_id: str) -> None:
        if self._service.has_user(user_id):
            return
        profile = self._store.load_profile(user_id)
        if profile is None:
            return
        self._service.restore_user(profile, self._store.records_of(user_id))

    def get_profile_payload(self, user_id: str) -> dict[str, Any]:
        """Return the user's profile payload."""
        self._hydrate(user_id)
        return self._service.get_profile_payload(user_id)

    def get_user_insights(self, user_id: str) -> dict[str, Any]:
        """Return the user's insights."""
        self._hydrate(user_id)
        return self._service.get_user_insights(user_id)

    def optimize_protocol(
        self, user_id: str, protocol_name: str, goal: OptimizationGoal
    ) -> dict[str, Any]:
        """Optimise a protocol for the user and goal."""
        self._hydrate(user_id)
        return self._service.optimize_protocol(user_id, protocol_name, goal)

    def recommend_modalities(
        self, user_id: str, target_state: str, max_modalities: int = 4
    ) -> list[dict[str, Any]]:
        """Recommend modalities for a target state."""
        self._hydrate(user_id)
        return self._service.recommend_modalities(user_id, target_state, max_modalities)

    def generate_custom_protocol(
        self, user_id: str, target_state: str, duration_minutes: float, goal: OptimizationGoal
    ) -> dict[str, Any]:
        """Generate a custom protocol for the user."""
        self._hydrate(user_id)
        return self._service.generate_custom_protocol(user_id, target_state, duration_minutes, goal)

    def export_profile(self, user_id: str) -> dict[str, Any]:
        """Export the user's profile."""
        self._hydrate(user_id)
        return self._service.export_profile(user_id)

    def record_session(self, **payload: Any) -> dict[str, Any]:
        """Record a session, then persist its replay entry and the updated profile."""
        user_id = str(payload["user_id"])
        self._hydrate(user_id)
        result = self._service.record_session(**payload)
        record, params = self._service.last_replay_entry(user_id)
        self._store.append_record(record, params)
        self._store.save_profile(self._service.get_or_create_profile(user_id))
        return result

    def import_profile(self, data: dict[str, Any], owner: str) -> bool:
        """Import a profile for ``owner`` and persist it; ``False`` when the service refuses it."""
        # Hydrate first: an import replaces only the profile, so the stored
        # history and optimiser observations must be live before it lands or a
        # later hydrate would be skipped and silently drop them.
        self._hydrate(owner)
        if not self._service.import_profile(data, owner):
            return False
        self._store.save_profile(self._service.get_or_create_profile(owner))
        return True
