# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual calibration contract and authority tests
"""Exercise exact visual metrology validation and immutable owner revisions."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.qualification import QualificationClaim
from fluctara.contracts.visual_dose import VisualCalibrationInput, VisualCalibrationProfile
from fluctara.db.models import Base, GenericStore
from fluctara.devices.visual_dose import (
    VisualCalibrationConflictError,
    VisualCalibrationNotFoundError,
    VisualCalibrationService,
)

NOW = datetime.now(UTC)


@pytest.fixture
def service() -> Iterator[VisualCalibrationService]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as db:
        yield VisualCalibrationService(db)
    engine.dispose()


def _request(**updates: object) -> VisualCalibrationInput:
    payload: dict[str, object] = {
        "idempotency_key": "visual.measurement.1",
        "profile_id": "visual.profile.display-1",
        "expected_revision": 0,
        "display_id": "display-1",
        "display_fingerprint": "1" * 64,
        "capability_revision": 4,
        "qualification_id": "qualification.visual-1",
        "qualification_version": 3,
        "calibration_id": "calibration.visual-1",
        "instrument_id": "meter-1",
        "instrument_calibration_ref": "lab-record:meter-1:2026-08",
        "measured_at": NOW - timedelta(hours=1),
        "expires_at": NOW + timedelta(days=30),
        "transfer": [
            {"drive": 0.0, "luminance_cd_m2": 0.2, "cie_x": 0.31, "cie_y": 0.33},
            {"drive": 0.5, "luminance_cd_m2": 45.0, "cie_x": 0.31, "cie_y": 0.33},
            {"drive": 1.0, "luminance_cd_m2": 120.0, "cie_x": 0.31, "cie_y": 0.33},
        ],
        "geometry": {
            "viewing_distance_m": 0.7,
            "horizontal_field_deg": 35.0,
            "vertical_field_deg": 22.0,
            "ambient_illuminance_lx": 80.0,
        },
        "refresh": {"minimum_hz": 120.0, "maximum_hz": 144.0, "variable_refresh": True},
        "uncertainty": {
            "luminance_percent": 2.0,
            "chromaticity_xy": 0.002,
            "timing_ms": 0.1,
            "coverage_factor": 2.0,
        },
    }
    payload.update(updates)
    return VisualCalibrationInput.model_validate(payload)


def _capability(**updates: object) -> CapabilityDescriptor:
    payload: dict[str, object] = {
        "schema": "fluctara.capability-descriptor.v1",
        "descriptor_id": "display-1",
        "revision": 4,
        "observed_at_ns": 1_786_609_000_000_000_000,
        "identity": {
            "runtime_device_id": "display-1",
            "manufacturer": "Instrumented display",
            "model_name": None,
            "hardware_revision": "1",
            "firmware_version": "1",
            "application_version": "0.2.0",
            "catalogue_type": None,
            "unknown_device": False,
        },
        "state": "present",
        "authority": "measured",
        "permissions": [],
        "transports": [
            {
                "transport_id": "browser.local",
                "kind": "local_api",
                "protocol": "request-animation-frame",
                "bidirectional": True,
                "encrypted": False,
                "authority": "adapter_reported",
            }
        ],
        "channels": [
            {
                "channel_id": "display.pixels",
                "role": "actuator",
                "modality_id": "visual_display",
                "site_ids": ["visual_field"],
                "rate": {
                    "minimum_hz": 120.0,
                    "maximum_hz": 144.0,
                    "preferred_hz": 120.0,
                    "supported_hz": [120.0, 144.0],
                },
                "formats": [
                    {
                        "format_id": "srgb.8bit",
                        "media_type": "application/vnd.fluctara.visual-drive",
                        "sample_type": "uint8",
                        "channel_count": 3,
                        "byte_order": "not_applicable",
                        "layout": "srgb",
                    }
                ],
                "clock": {
                    "clock_id": "browser.performance",
                    "domain": "host.monotonic",
                    "synchronization": "host_aligned",
                    "resolution_ns": 1000,
                    "maximum_error_ns": 1_000_000,
                    "drift_ppm": 20.0,
                    "authority": "measured",
                },
                "transport_ids": ["browser.local"],
                "permission_ids": [],
                "telemetry": [],
                "calibration": {
                    "state": "current",
                    "calibration_id": "calibration.visual-1",
                    "observed_at_ns": 1_786_605_400_000_000_000,
                    "expires_at_ns": 1_789_197_400_000_000_000,
                    "authority": "measured",
                    "source_ref": "visual.profile.display-1",
                },
                "limits": [
                    {
                        "limit_id": "display.luminance",
                        "quantity": "luminance",
                        "unit": "cd/m2",
                        "minimum": 0.2,
                        "maximum": 120.0,
                        "certainty": "qualified_device_profile",
                        "source_ref": "visual.profile.display-1",
                    }
                ],
                "qualification_state": "qualified_output",
                "degraded_mode_ids": [],
            }
        ],
        "degraded_modes": [],
    }
    payload.update(updates)
    return CapabilityDescriptor.model_validate(payload)


def _qualification(**updates: object) -> QualificationClaim:
    payload: dict[str, object] = {
        "schema": "fluctara.qualification-claim.v1",
        "qualification_id": "qualification.visual-1",
        "version": 3,
        "target": {
            "device_id": "display-1",
            "firmware_version": "1",
            "operating_system": "linux",
            "operating_system_version": "6.8",
            "application_id": "fluctara",
            "application_version": "0.2.0",
            "site_ids": ["visual_field"],
            "protocol_id": "programme.visual",
            "protocol_version": "1.0.0",
            "measure_ids": [],
            "actuator_ids": ["display.pixels"],
        },
        "status": "qualified",
        "evidence": [],
        "limitations": [],
        "expires_at": NOW + timedelta(days=30),
        "created_at": NOW - timedelta(days=1),
        "operator_id": "operator.visual",
        "previous_claim_sha256": "2" * 64,
        "claim_sha256": "3" * 64,
    }
    payload.update(updates)
    return QualificationClaim.model_validate(payload)


def _capability_with_channel(**updates: object) -> CapabilityDescriptor:
    payload = _capability().model_dump(mode="json", by_alias=True)
    payload["channels"][0].update(updates)
    return CapabilityDescriptor.model_validate(payload)


def _qualification_with_target(**updates: object) -> QualificationClaim:
    payload = _qualification().model_dump(mode="json", by_alias=True)
    payload["target"].update(updates)
    return QualificationClaim.model_validate(payload)


def test_contract_rejects_non_monotonic_luminance() -> None:
    payload = _request().model_dump(mode="json")
    payload["transfer"][1]["luminance_cd_m2"] = 0.1
    with pytest.raises(ValidationError, match="luminance must increase"):
        VisualCalibrationInput.model_validate(payload)


def test_contract_requires_zero_drive_endpoint() -> None:
    payload = _request().model_dump(mode="json")
    payload["transfer"][0]["drive"] = 0.1
    with pytest.raises(ValidationError, match="exact drive endpoints"):
        VisualCalibrationInput.model_validate(payload)


def test_contract_rejects_duplicate_drive_point() -> None:
    payload = _request().model_dump(mode="json")
    payload["transfer"][1]["drive"] = 0.0
    with pytest.raises(ValidationError, match="drive values must increase"):
        VisualCalibrationInput.model_validate(payload)


def test_contract_rejects_impossible_chromaticity() -> None:
    payload = _request().model_dump(mode="json")
    payload["transfer"][0].update({"cie_x": 0.7, "cie_y": 0.4})
    with pytest.raises(ValidationError, match=r"CIE x \+ y"):
        VisualCalibrationInput.model_validate(payload)


def test_contract_rejects_inverted_refresh_envelope() -> None:
    payload = _request().model_dump(mode="json")
    payload["refresh"] = {"minimum_hz": 144, "maximum_hz": 120, "variable_refresh": True}
    with pytest.raises(ValidationError, match="maximum refresh"):
        VisualCalibrationInput.model_validate(payload)


def test_contract_rejects_range_labelled_fixed_refresh() -> None:
    payload = _request().model_dump(mode="json")
    payload["refresh"] = {"minimum_hz": 120, "maximum_hz": 144, "variable_refresh": False}
    with pytest.raises(ValidationError, match="fixed-refresh"):
        VisualCalibrationInput.model_validate(payload)


def test_contract_requires_aware_measurement_time() -> None:
    payload = _request().model_dump(mode="json")
    payload["measured_at"] = "2026-08-13T08:00:00"
    with pytest.raises(ValidationError, match="UTC offset"):
        VisualCalibrationInput.model_validate(payload)


def test_contract_requires_expiry_after_measurement() -> None:
    payload = _request().model_dump(mode="json")
    payload["expires_at"] = payload["measured_at"]
    with pytest.raises(ValidationError, match="expiry must follow"):
        VisualCalibrationInput.model_validate(payload)


def test_service_persists_first_revision(
    service: VisualCalibrationService,
) -> None:
    first = service.record("alice", _request(), _capability(), _qualification())
    assert first.revision == 1


def test_service_replays_same_idempotent_input(
    service: VisualCalibrationService,
) -> None:
    first = service.record("alice", _request(), _capability(), _qualification())
    replay = service.record("alice", _request(), _capability(), _qualification())
    assert replay == first


def test_service_appends_immutable_revision(
    service: VisualCalibrationService,
) -> None:
    first = service.record("alice", _request(), _capability(), _qualification())
    revised = service.record(
        "alice",
        _request(
            idempotency_key="visual.measurement.2",
            expected_revision=1,
            display_fingerprint="4" * 64,
        ),
        _capability(),
        _qualification(),
    )
    assert revised.revision == 2
    assert revised.profile_sha256 != first.profile_sha256


def test_service_returns_current_revision(
    service: VisualCalibrationService,
) -> None:
    revised = service.record("alice", _request(), _capability(), _qualification())
    assert service.get_profile("alice", revised.input.profile_id) == revised


def test_service_lists_current_revisions(
    service: VisualCalibrationService,
) -> None:
    revised = service.record("alice", _request(), _capability(), _qualification())
    assert service.list_profiles("alice") == (revised,)


def test_service_hides_foreign_owner_profile(
    service: VisualCalibrationService,
) -> None:
    revised = service.record("alice", _request(), _capability(), _qualification())
    with pytest.raises(VisualCalibrationNotFoundError):
        service.get_profile("bob", revised.input.profile_id)


def test_service_rejects_stale_capability_revision(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="revision is stale"):
        service.record(
            "alice",
            _request(capability_revision=3),
            _capability(),
            _qualification(),
        )


def test_service_rejects_disconnected_display(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="not currently available"):
        service.record("alice", _request(), _capability(state="disconnected"), _qualification())


def test_service_rejects_suspended_qualification(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="not active"):
        service.record("alice", _request(), _capability(), _qualification(status="suspended"))


def test_service_rejects_stale_qualification_version(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="version is stale"):
        service.record(
            "alice",
            _request(qualification_version=2),
            _capability(),
            _qualification(),
        )


def test_service_rejects_expired_measurement(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="already expired"):
        service.record(
            "alice",
            _request(
                measured_at=NOW - timedelta(days=2),
                expires_at=NOW - timedelta(days=1),
            ),
            _capability(),
            _qualification(),
        )


def test_service_rejects_conflicting_idempotency_input(
    service: VisualCalibrationService,
) -> None:
    service.record("alice", _request(), _capability(), _qualification())
    with pytest.raises(VisualCalibrationConflictError, match="idempotency key was reused"):
        service.record(
            "alice",
            _request(display_fingerprint="9" * 64),
            _capability(),
            _qualification(),
        )


def test_service_requires_zero_revision_for_new_profile(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="expected_revision must be zero"):
        service.record(
            "alice",
            _request(expected_revision=1),
            _capability(),
            _qualification(),
        )


def test_service_rejects_optimistic_revision_conflict(
    service: VisualCalibrationService,
) -> None:
    service.record("alice", _request(), _capability(), _qualification())
    with pytest.raises(VisualCalibrationConflictError, match="expected revision 2"):
        service.record(
            "alice",
            _request(idempotency_key="visual.measurement.2", expected_revision=2),
            _capability(),
            _qualification(),
        )


def test_service_rejects_display_identity_mismatch(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="display does not match"):
        service.record("alice", _request(display_id="display-2"), _capability(), _qualification())


def test_service_rejects_qualification_identity_mismatch(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="qualification identity mismatch"):
        service.record(
            "alice",
            _request(qualification_id="qualification.visual-2"),
            _capability(),
            _qualification(),
        )


def test_service_rejects_qualification_for_another_display(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="targets another display"):
        service.record(
            "alice",
            _request(),
            _capability(),
            _qualification_with_target(device_id="display-2"),
        )


def test_service_requires_visual_actuator_channel(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="no visual actuator"):
        service.record(
            "alice",
            _request(),
            _capability_with_channel(modality_id="tactile_local"),
            _qualification(),
        )


def test_service_requires_current_channel_calibration_identity(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="calibration id is not current"):
        service.record(
            "alice",
            _request(calibration_id="calibration.visual-2"),
            _capability(),
            _qualification(),
        )


def test_service_requires_instrument_measured_calibration(
    service: VisualCalibrationService,
) -> None:
    unavailable = {
        "state": "missing",
        "calibration_id": "calibration.visual-1",
        "observed_at_ns": None,
        "expires_at_ns": None,
        "authority": "unavailable",
        "source_ref": None,
    }
    with pytest.raises(VisualCalibrationConflictError, match="current instrument-measured"):
        service.record(
            "alice",
            _request(),
            _capability_with_channel(calibration=unavailable),
            _qualification(),
        )


def test_service_requires_qualified_visual_actuator_identity(
    service: VisualCalibrationService,
) -> None:
    with pytest.raises(VisualCalibrationConflictError, match="does not name"):
        service.record(
            "alice",
            _request(),
            _capability(),
            _qualification_with_target(actuator_ids=["display.other"]),
        )


def test_service_rejects_malformed_persisted_profile() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    profile_id = _request().profile_id
    key = hashlib.sha256(f"alice\0{profile_id}".encode()).hexdigest()
    with factory() as db:
        db.add(
            GenericStore(
                engine="visual_calibration_profiles",
                entity_type="profile",
                entity_id=key,
                user_id="alice",
                data_json=json.dumps({"profile": "invalid"}),
            )
        )
        db.commit()
        with pytest.raises(VisualCalibrationConflictError, match="stored visual calibration"):
            VisualCalibrationService(db).get_profile("alice", profile_id)
    engine.dispose()


def test_service_rejects_persisted_profile_under_wrong_identity() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    requested = _request()
    stored_request = _request(profile_id="visual.profile.display-other")
    stored = VisualCalibrationProfile(
        revision=1,
        profile_sha256="6" * 64,
        input=stored_request,
    )
    key = hashlib.sha256(f"alice\0{requested.profile_id}".encode()).hexdigest()
    with factory() as db:
        db.add(
            GenericStore(
                engine="visual_calibration_profiles",
                entity_type="profile",
                entity_id=key,
                user_id="alice",
                data_json=json.dumps(
                    {
                        "profile": stored.model_dump(mode="json"),
                        "inputs": {stored_request.idempotency_key: "stored-input"},
                        "results": {},
                    }
                ),
            )
        )
        db.commit()
        with pytest.raises(VisualCalibrationConflictError, match="identity mismatch"):
            VisualCalibrationService(db).record(
                "alice",
                _request(
                    idempotency_key="visual.measurement.2",
                    expected_revision=1,
                ),
                _capability(),
                _qualification(),
            )
    engine.dispose()
