# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual calibration profile authority
"""Owner-scoped immutable display-metrology revisions with exact tuple checks."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.contracts.capability import (
    CalibrationState,
    CapabilityDescriptor,
    CapabilityRole,
    DeviceCapabilityState,
    DiscoveryAuthority,
)
from fluctara.contracts.qualification import QualificationClaim, QualificationStatus
from fluctara.contracts.visual_dose import VisualCalibrationInput, VisualCalibrationProfile
from fluctara.db.persistent import PersistentEngineMixin

_VISUAL_MODALITIES = frozenset({"visual_display", "optical_emitter"})
_ACTIVE_QUALIFICATIONS = frozenset({QualificationStatus.QUALIFIED, QualificationStatus.LIMITED})


class VisualCalibrationNotFoundError(LookupError):
    """An owner-scoped visual calibration profile does not exist."""


class VisualCalibrationConflictError(ValueError):
    """Visual evidence conflicts with current capability or qualification truth."""


def _canonical(value: object) -> str:
    """Render calibration data as compact JSON with stable key order."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _digest(request: VisualCalibrationInput, revision: int) -> str:
    """Hash the calibration request together with the profile revision."""
    payload = {"revision": revision, "input": request.model_dump(mode="json")}
    return hashlib.sha256(_canonical(payload).encode()).hexdigest()


class VisualCalibrationService(PersistentEngineMixin):
    """Persist exact instrument measurements without promoting unsupported displays."""

    _engine_name = "visual_calibration_profiles"
    _seal_at_rest = True

    def __init__(
        self,
        db: Session | None = None,
    ) -> None:
        """Bind the store to ``db``, or keep profiles in memory without one."""
        self._init_persistent(db)

    @staticmethod
    def _owner_key(owner_id: str, profile_id: str) -> str:
        """Hash the owner and visual profile IDs together for storage."""
        return hashlib.sha256(f"{owner_id}\0{profile_id}".encode()).hexdigest()

    @staticmethod
    def _profile(value: object) -> VisualCalibrationProfile:
        """Require a profile object and validate the stored visual calibration."""
        if not isinstance(value, dict):
            raise VisualCalibrationConflictError("stored visual calibration is malformed")
        return VisualCalibrationProfile.model_validate(value)

    def record(
        self,
        owner_id: str,
        request: VisualCalibrationInput,
        capability: CapabilityDescriptor,
        qualification: QualificationClaim,
    ) -> VisualCalibrationProfile:
        """Append or replay one revision after checking every external authority."""
        self._validate_authorities(request, capability, qualification)
        if request.expires_at <= datetime.now(UTC):
            raise VisualCalibrationConflictError("visual calibration is already expired")
        key = self._owner_key(owner_id, request.profile_id)
        wire = _canonical(request.model_dump(mode="json"))

        def create() -> dict[str, Any]:
            """Require revision zero for a new profile and retain the initial request result."""
            if request.expected_revision != 0:
                raise VisualCalibrationConflictError("new profile expected_revision must be zero")
            profile = VisualCalibrationProfile(
                revision=1,
                profile_sha256=_digest(request, 1),
                input=request,
            )
            return {
                "profile": profile.model_dump(mode="json", by_alias=True),
                "inputs": {request.idempotency_key: wire},
                "results": {
                    request.idempotency_key: profile.model_dump(mode="json", by_alias=True)
                },
            }

        def revise(record: dict[str, Any]) -> dict[str, Any]:
            """Reuse a matching request or store a new profile revision with its replay result."""
            inputs = record.setdefault("inputs", {})
            prior = inputs.get(request.idempotency_key)
            if prior is not None:
                if prior != wire:
                    raise VisualCalibrationConflictError(
                        "visual calibration idempotency key was reused"
                    )
                return record
            current = self._profile(record.get("profile"))
            if current.input.profile_id != request.profile_id:
                raise VisualCalibrationConflictError("stored visual profile identity mismatch")
            if current.revision != request.expected_revision:
                raise VisualCalibrationConflictError(
                    f"expected revision {request.expected_revision}, current revision is "
                    f"{current.revision}"
                )
            revision = current.revision + 1
            profile = VisualCalibrationProfile(
                revision=revision,
                profile_sha256=_digest(request, revision),
                input=request,
            )
            inputs[request.idempotency_key] = wire
            result = profile.model_dump(mode="json", by_alias=True)
            record["profile"] = result
            record.setdefault("results", {})[request.idempotency_key] = result
            return record

        record = self._mutate("profile", key, revise, user_id=owner_id, create_default=create)
        assert record is not None
        result = record.get("results", {}).get(request.idempotency_key)
        return self._profile(result)

    def list_profiles(self, owner_id: str) -> tuple[VisualCalibrationProfile, ...]:
        """Return current visual calibration revisions owned by one account."""
        return tuple(
            self._profile(record.get("profile"))
            for record in self._list_entities("profile", owner_id, limit=None)
        )

    def get_profile(self, owner_id: str, profile_id: str) -> VisualCalibrationProfile:
        """Return one current owner-scoped visual calibration revision."""
        record = self._load_owned("profile", self._owner_key(owner_id, profile_id), owner_id)
        if record is None:
            raise VisualCalibrationNotFoundError("visual calibration profile not found")
        return self._profile(record.get("profile"))

    @staticmethod
    def _validate_authorities(
        request: VisualCalibrationInput,
        capability: CapabilityDescriptor,
        qualification: QualificationClaim,
    ) -> None:
        """Check that the capability and authority records identify the calibrated actuator."""
        if capability.descriptor_id != request.display_id:
            raise VisualCalibrationConflictError("calibration display does not match capability")
        if capability.revision != request.capability_revision:
            raise VisualCalibrationConflictError("calibration capability revision is stale")
        if capability.state not in {DeviceCapabilityState.PRESENT, DeviceCapabilityState.DEGRADED}:
            raise VisualCalibrationConflictError("display capability is not currently available")
        if qualification.qualification_id != request.qualification_id:
            raise VisualCalibrationConflictError("calibration qualification identity mismatch")
        if qualification.version != request.qualification_version:
            raise VisualCalibrationConflictError("calibration qualification version is stale")
        if qualification.status not in _ACTIVE_QUALIFICATIONS:
            raise VisualCalibrationConflictError("display qualification is not active")
        if qualification.target.device_id != request.display_id:
            raise VisualCalibrationConflictError("qualification targets another display")
        visual_channels = tuple(
            channel
            for channel in capability.channels
            if channel.role is CapabilityRole.ACTUATOR and channel.modality_id in _VISUAL_MODALITIES
        )
        if not visual_channels:
            raise VisualCalibrationConflictError("capability has no visual actuator channel")
        matching = tuple(
            channel
            for channel in visual_channels
            if channel.calibration.calibration_id == request.calibration_id
        )
        if not matching:
            raise VisualCalibrationConflictError(
                "calibration id is not current on a visual channel"
            )
        if any(
            channel.calibration.state is not CalibrationState.CURRENT
            or channel.calibration.authority is not DiscoveryAuthority.MEASURED
            for channel in matching
        ):
            raise VisualCalibrationConflictError(
                "visual calibration requires current instrument-measured capability evidence"
            )
        qualified_actuators = set(qualification.target.actuator_ids)
        if not any(
            channel.channel_id in qualified_actuators
            or channel.calibration.calibration_id in qualified_actuators
            for channel in matching
        ):
            raise VisualCalibrationConflictError(
                "qualification does not name the calibrated visual actuator"
            )
