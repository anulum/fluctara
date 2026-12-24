# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consumer Output Compatibility Service
"""Owner-scoped consumer-output profiles and voluntary compatibility evidence."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Literal

from sqlalchemy.orm import Session

from fluctara.contracts.consumer_output import (
    AdaptationState,
    ConsumerOutputFeedback,
    ConsumerOutputFeedbackCorrection,
    ConsumerOutputFeedbackDelete,
    ConsumerOutputFeedbackDeletion,
    ConsumerOutputFeedbackInput,
    ConsumerOutputFeedbackRevision,
    ConsumerOutputObservation,
    ConsumerOutputProfile,
    PermissionState,
    RouteState,
)
from fluctara.db.persistent import PersistentEngineMixin

_ADAPTED_DEPTHS: dict[int, Literal[16, 24, 32]] = {
    44_100: 16,
    48_000: 24,
    96_000: 24,
    192_000: 32,
}
_PROFILE_TTL_MS = 300_000
# A page observes its route again every five minutes, and each observation keeps its answer for
# an exact replay. A retry follows within moments, so only the newest answers have to stay.
_REPLAYED_OBSERVATIONS = 50


class ConsumerOutputNotFoundError(LookupError):
    """An owner-scoped profile or feedback record was not found."""


class ConsumerOutputConflictError(ValueError):
    """An idempotency identity or optimistic revision conflicts."""


def _canonical(value: Any) -> str:
    """Serialise feedback data as compact ASCII JSON with stable key order."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


class ConsumerOutputCompatibilityService(PersistentEngineMixin):
    """Persist privacy-minimised profiles and encrypted voluntary reports."""

    _engine_name = "consumer_output_compatibility"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind the store to ``db``, or keep records in memory without one."""
        self._init_persistent(db)

    @staticmethod
    def _owner_key(owner_id: str, record_id: str) -> str:
        """Hash the owner and record identifiers together for storage."""
        return hashlib.sha256(f"{owner_id}\0{record_id}".encode()).hexdigest()

    @staticmethod
    def _profile_id(route_fingerprint: str) -> str:
        """Derive the output profile ID from the first 24 characters of the route fingerprint."""
        return f"output.{route_fingerprint[:24]}"

    @staticmethod
    def _profile(record: dict[str, Any]) -> ConsumerOutputProfile:
        """Validate the output profile stored in a compatibility record."""
        payload = record.get("profile")
        if not isinstance(payload, dict):
            raise ConsumerOutputConflictError("stored output profile is malformed")
        return ConsumerOutputProfile.model_validate(payload)

    @staticmethod
    def _feedback(record: dict[str, Any]) -> ConsumerOutputFeedback:
        """Reject deleted feedback and validate the remaining feedback payload."""
        if record.get("deleted") is True:
            raise ConsumerOutputNotFoundError("consumer output feedback not found")
        payload = record.get("feedback")
        if not isinstance(payload, dict):
            raise ConsumerOutputConflictError("stored output feedback is malformed")
        return ConsumerOutputFeedback.model_validate(payload)

    @staticmethod
    def _adapt(
        observation: ConsumerOutputObservation,
        profile_id: str,
        revision: int,
    ) -> ConsumerOutputProfile:
        """Derive playback limits, binaural eligibility and expiry from the route."""
        reasons: list[str] = []
        state = AdaptationState.ADAPTED
        playback_allowed = True
        binaural_eligible = True

        rate = observation.sample_rate_hz
        channels = observation.max_channel_count
        if observation.route_state is RouteState.DISCONNECTED:
            state = AdaptationState.BLOCKED
            playback_allowed = False
            binaural_eligible = False
            reasons.append("route.disconnected")
        elif observation.route_state is not RouteState.ACTIVE:
            state = AdaptationState.CONSERVATIVE
            reasons.append("route.unconfirmed")

        if observation.permission is not PermissionState.GRANTED:
            state = max(state, AdaptationState.CONSERVATIVE, key=list(AdaptationState).index)
            reasons.append(f"permission.{observation.permission.value}")

        exact_rate = int(rate) if rate is not None and rate.is_integer() else None
        if exact_rate not in _ADAPTED_DEPTHS:
            if state is not AdaptationState.BLOCKED:
                state = AdaptationState.CONSERVATIVE
            reasons.append("sample_rate.unknown_or_unsupported")
            render_rate = 44_100 if playback_allowed else None
            render_depth: Literal[16, 24, 32] | None = 16 if playback_allowed else None
        else:
            render_rate = exact_rate if playback_allowed else None
            render_depth = _ADAPTED_DEPTHS[exact_rate] if playback_allowed else None

        if channels is None or channels < 2 or channels > 32:
            binaural_eligible = False
            if state is not AdaptationState.BLOCKED:
                state = AdaptationState.CONSERVATIVE
            reason = "channels.mono" if channels == 1 else "channels.unknown_or_contradictory"
            reasons.append(reason)
        render_channels: Literal[1, 2] | None = (
            None if not playback_allowed else (2 if channels is None or channels >= 2 else 1)
        )

        if observation.output_latency_s is not None and observation.output_latency_s > 2:
            if state is not AdaptationState.BLOCKED:
                state = AdaptationState.CONSERVATIVE
            reasons.append("latency.contradictory")

        if state is not AdaptationState.ADAPTED:
            binaural_eligible = False
        if not reasons:
            reasons.append("runtime_facts.supported")
        return ConsumerOutputProfile(
            profile_id=profile_id,
            revision=revision,
            observation=observation,
            adaptation_state=state,
            playback_allowed=playback_allowed,
            binaural_eligible=binaural_eligible,
            render_sample_rate_hz=render_rate,
            render_bit_depth=render_depth,
            render_channel_count=render_channels,
            reason_codes=tuple(reasons),
            retest_after_ms=observation.observed_at_ms + _PROFILE_TTL_MS,
        )

    def record_observation(
        self, owner_id: str, observation: ConsumerOutputObservation
    ) -> ConsumerOutputProfile:
        """Create or revise the route profile, replaying recent observation ids exactly."""
        profile_id = self._profile_id(observation.route_fingerprint)
        key = self._owner_key(owner_id, profile_id)
        input_wire = observation.model_dump(mode="json")

        def create() -> dict[str, Any]:
            """Create the first profile revision and record the originating observation."""
            profile = self._adapt(observation, profile_id, 1)
            return {
                "profile": profile.model_dump(mode="json"),
                "observation_inputs": {observation.observation_id: _canonical(input_wire)},
                "observation_results": {
                    observation.observation_id: profile.model_dump(mode="json")
                },
            }

        def revise(record: dict[str, Any]) -> dict[str, Any]:
            """Replay a matching observation or update the profile for a new observation."""
            inputs = record.setdefault("observation_inputs", {})
            prior = inputs.get(observation.observation_id)
            wire = _canonical(input_wire)
            if prior is not None:
                if prior != wire:
                    raise ConsumerOutputConflictError(
                        "observation_id was reused with different input"
                    )
                return record
            current = self._profile(record)
            profile = self._adapt(observation, profile_id, current.revision + 1)
            inputs[observation.observation_id] = wire
            results = record.setdefault("observation_results", {})
            results[observation.observation_id] = profile.model_dump(mode="json")
            oldest = profile.revision - _REPLAYED_OBSERVATIONS
            record["observation_results"] = {
                key: value for key, value in results.items() if value["revision"] > oldest
            }
            record["observation_inputs"] = {
                key: value for key, value in inputs.items() if key in record["observation_results"]
            }
            record["profile"] = profile.model_dump(mode="json")
            return record

        record = self._mutate("profile", key, revise, user_id=owner_id, create_default=create)
        assert record is not None
        result = record.get("observation_results", {}).get(observation.observation_id)
        if not isinstance(result, dict):
            raise ConsumerOutputConflictError("stored output observation result is malformed")
        return ConsumerOutputProfile.model_validate(result)

    def list_profiles(self, owner_id: str) -> tuple[ConsumerOutputProfile, ...]:
        """Return every consumer-output profile owned by ``owner_id``."""
        return tuple(
            self._profile(record) for record in self._list_entities("profile", owner_id, limit=None)
        )

    def get_profile(self, owner_id: str, profile_id: str) -> ConsumerOutputProfile:
        """Return one owner-scoped consumer-output profile."""
        record = self._load_owned("profile", self._owner_key(owner_id, profile_id), owner_id)
        if record is None:
            raise ConsumerOutputNotFoundError("consumer output profile not found")
        return self._profile(record)

    def create_feedback(
        self, owner_id: str, request: ConsumerOutputFeedbackInput
    ) -> ConsumerOutputFeedback:
        """Create idempotent, revision-bound compatibility feedback."""
        identity = hashlib.sha256(
            owner_id.encode() + b"\0" + request.idempotency_key.encode()
        ).hexdigest()
        feedback_id = f"feedback.{identity[:24]}"
        key = self._owner_key(owner_id, feedback_id)
        input_wire = _canonical(request.model_dump(mode="json"))
        existing = self._load_owned("feedback", key, owner_id)
        if existing is not None:
            if existing.get("deleted") is True:
                raise ConsumerOutputConflictError("feedback idempotency identity was deleted")
            if existing.get("create_input") != input_wire:
                raise ConsumerOutputConflictError("idempotency key was reused with different input")
            return self._feedback(existing)
        profile = self.get_profile(owner_id, request.profile_id)
        if profile.revision != request.profile_revision:
            raise ConsumerOutputConflictError(
                f"profile revision {request.profile_revision} is stale; "
                f"current revision is {profile.revision}"
            )
        if profile.observation.build_id != request.build_id:
            raise ConsumerOutputConflictError("feedback build does not match the linked profile")
        now = int(time.time() * 1000)
        feedback = ConsumerOutputFeedback(
            feedback_id=feedback_id,
            current_revision=1,
            revisions=(
                ConsumerOutputFeedbackRevision(revision=1, corrected_at_ms=now, feedback=request),
            ),
        )
        proposed = {
            "deleted": False,
            "feedback": feedback.model_dump(mode="json"),
            "create_input": input_wire,
            "correction_inputs": {},
        }
        stored = self._store_if_absent("feedback", key, proposed, user_id=owner_id)
        if stored.get("deleted") is True:
            raise ConsumerOutputConflictError("feedback idempotency identity was deleted")
        if stored.get("create_input") != proposed["create_input"]:
            raise ConsumerOutputConflictError("idempotency key was reused with different input")
        return self._feedback(stored)

    def list_feedback(self, owner_id: str) -> tuple[ConsumerOutputFeedback, ...]:
        """Return non-deleted compatibility feedback owned by ``owner_id``."""
        results: list[ConsumerOutputFeedback] = []
        for record in self._list_entities("feedback", owner_id, limit=None):
            if record.get("deleted") is not True:
                results.append(self._feedback(record))
        return tuple(results)

    def get_feedback(self, owner_id: str, feedback_id: str) -> ConsumerOutputFeedback:
        """Return one owner-scoped compatibility-feedback record."""
        record = self._load_owned("feedback", self._owner_key(owner_id, feedback_id), owner_id)
        if record is None:
            raise ConsumerOutputNotFoundError("consumer output feedback not found")
        return self._feedback(record)

    def correct_feedback(
        self,
        owner_id: str,
        feedback_id: str,
        request: ConsumerOutputFeedbackCorrection,
    ) -> ConsumerOutputFeedback:
        """Append an idempotent correction to compatibility feedback."""
        key = self._owner_key(owner_id, feedback_id)
        wire = _canonical(request.model_dump(mode="json"))
        existing = self._load_owned("feedback", key, owner_id)
        if existing is None:
            raise ConsumerOutputNotFoundError("consumer output feedback not found")
        prior = existing.get("correction_inputs", {}).get(request.idempotency_key)
        if prior is not None:
            if prior != wire:
                raise ConsumerOutputConflictError(
                    "correction idempotency key was reused with different input"
                )
            result = existing.get("correction_results", {}).get(request.idempotency_key)
            if not isinstance(result, dict):
                raise ConsumerOutputConflictError("stored correction result is malformed")
            return ConsumerOutputFeedback.model_validate(result)
        profile = self.get_profile(owner_id, request.replacement.profile_id)
        if profile.revision != request.replacement.profile_revision:
            raise ConsumerOutputConflictError("replacement profile revision is stale")
        if profile.observation.build_id != request.replacement.build_id:
            raise ConsumerOutputConflictError("replacement build does not match linked profile")

        def correct(record: dict[str, Any]) -> dict[str, Any]:
            """Apply a feedback correction and track its input for replay."""
            current = self._feedback(record)
            corrections = record.setdefault("correction_inputs", {})
            prior = corrections.get(request.idempotency_key)
            if prior is not None:
                if prior != wire:
                    raise ConsumerOutputConflictError(
                        "correction idempotency key was reused with different input"
                    )
                return record
            if current.current_revision != request.expected_revision:
                raise ConsumerOutputConflictError(
                    f"expected revision {request.expected_revision}, "
                    f"current revision is {current.current_revision}"
                )
            next_revision = current.current_revision + 1
            revisions = (
                *current.revisions,
                ConsumerOutputFeedbackRevision(
                    revision=next_revision,
                    corrected_at_ms=int(time.time() * 1000),
                    feedback=request.replacement,
                ),
            )
            updated = ConsumerOutputFeedback(
                feedback_id=feedback_id,
                current_revision=next_revision,
                revisions=revisions,
            )
            corrections[request.idempotency_key] = wire
            record["feedback"] = updated.model_dump(mode="json")
            record.setdefault("correction_results", {})[request.idempotency_key] = (
                updated.model_dump(mode="json")
            )
            return record

        record = self._mutate("feedback", key, correct, user_id=owner_id)
        if record is None:
            raise ConsumerOutputNotFoundError("consumer output feedback not found")
        result = record.get("correction_results", {}).get(request.idempotency_key)
        if not isinstance(result, dict):
            raise ConsumerOutputConflictError("stored correction result is malformed")
        return ConsumerOutputFeedback.model_validate(result)

    def delete_feedback(
        self,
        owner_id: str,
        feedback_id: str,
        request: ConsumerOutputFeedbackDelete,
    ) -> ConsumerOutputFeedbackDeletion:
        """Erase feedback content while retaining a minimal deletion tombstone."""
        key = self._owner_key(owner_id, feedback_id)
        wire = _canonical(request.model_dump(mode="json"))

        def erase(record: dict[str, Any]) -> dict[str, Any]:
            """Record deletion and reject a repeated request with conflicting input."""
            if record.get("deleted") is True:
                if record.get("delete_input") != wire:
                    raise ConsumerOutputConflictError("feedback was already deleted")
                return record
            current = self._feedback(record)
            if current.current_revision != request.expected_revision:
                raise ConsumerOutputConflictError(
                    f"expected revision {request.expected_revision}, "
                    f"current revision is {current.current_revision}"
                )
            deletion = ConsumerOutputFeedbackDeletion(
                feedback_id=feedback_id,
                deleted_revision=current.current_revision,
                deleted_at_ms=int(time.time() * 1000),
            )
            record.clear()
            record.update(
                deleted=True,
                delete_input=wire,
                deletion=deletion.model_dump(mode="json"),
            )
            return record

        record = self._mutate("feedback", key, erase, user_id=owner_id)
        if record is None:
            raise ConsumerOutputNotFoundError("consumer output feedback not found")
        return ConsumerOutputFeedbackDeletion.model_validate(record["deletion"])
