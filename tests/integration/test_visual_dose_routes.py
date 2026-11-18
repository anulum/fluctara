# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual calibration API integration tests
"""Prove authenticated profile custody through real capability and qualification stores."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.visual_dose import VisualCalibrationProfile
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.unit.test_visual_dose import NOW, _capability, _request

API = "/api/v1/capabilities"
QUALIFICATION_API = "/api/v1/qualification"

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_app = create_app()
_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _prepare_authorities(client: TestClient) -> None:
    descriptor = _capability().model_dump(mode="json", by_alias=True)
    assert client.post(f"{API}/devices", json=descriptor).status_code == 200
    claim = client.post(
        f"{QUALIFICATION_API}/claims",
        json={
            "qualification_id": "qualification.visual-1",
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
            "evidence": [
                {
                    "evidence_id": "evidence.visual.positive",
                    "kind": "validation",
                    "result": "positive",
                    "artifact_sha256": "5" * 64,
                    "observed_at": NOW.isoformat(),
                    "expires_at": _request().expires_at.isoformat(),
                    "calibration_id": "calibration.visual-1",
                }
            ],
            "limitations": [],
            "expires_at": _request().expires_at.isoformat(),
        },
    )
    assert claim.status_code == 201
    for version, target in ((1, "under_review"), (2, "qualified")):
        transitioned = client.post(
            f"{QUALIFICATION_API}/claims/qualification.visual-1/transitions",
            json={
                "expected_version": version,
                "target_status": target,
                "reason_code": f"visual.{target}",
                "evidence_ids": ["evidence.visual.positive"],
            },
        )
        assert transitioned.status_code == 200


@pytest.fixture
def prepared_alice() -> Iterator[TestClient]:
    alice = _as("alice-visual")
    _prepare_authorities(alice)
    yield alice
    alice.close()


def _record_calibration(client: TestClient) -> dict[str, Any]:
    body = _request().model_dump(mode="json")
    created = client.post(f"{API}/visual-calibrations", json=body)
    assert created.status_code == 200
    profile = VisualCalibrationProfile.model_validate(created.json())
    return profile.model_dump(mode="json", by_alias=True)


def test_visual_calibration_records_instrument_evidence(
    prepared_alice: TestClient,
) -> None:
    profile = _record_calibration(prepared_alice)
    assert profile["revision"] == 1
    assert profile["input"]["instrument_calibration_ref"] == "lab-record:meter-1:2026-08"


def test_visual_calibration_replays_identical_request(
    prepared_alice: TestClient,
) -> None:
    profile = _record_calibration(prepared_alice)
    replay = prepared_alice.post(
        f"{API}/visual-calibrations",
        json=_request().model_dump(mode="json"),
    )
    assert replay.json() == profile


def test_visual_calibration_lists_current_owner_profile(
    prepared_alice: TestClient,
) -> None:
    profile = _record_calibration(prepared_alice)
    assert prepared_alice.get(f"{API}/visual-calibrations").json() == [profile]


def test_visual_calibration_reads_current_owner_profile(
    prepared_alice: TestClient,
) -> None:
    profile = _record_calibration(prepared_alice)
    response = prepared_alice.get(f"{API}/visual-calibrations/visual.profile.display-1")
    assert response.json() == profile


def test_visual_calibration_list_excludes_foreign_owner(
    prepared_alice: TestClient,
) -> None:
    _record_calibration(prepared_alice)
    bob = _as("bob-visual")
    try:
        assert bob.get(f"{API}/visual-calibrations").json() == []
    finally:
        bob.close()


def test_visual_calibration_read_hides_foreign_owner(
    prepared_alice: TestClient,
) -> None:
    _record_calibration(prepared_alice)
    bob = _as("bob-visual")
    try:
        response = bob.get(f"{API}/visual-calibrations/visual.profile.display-1")
        assert (response.status_code, response.json()) == (
            404,
            {"detail": "visual calibration profile not found"},
        )
    finally:
        bob.close()


def test_visual_calibration_rejects_stale_capability_revision() -> None:
    alice = _as("alice-visual-conflict")
    _prepare_authorities(alice)
    body = _request(capability_revision=3).model_dump(mode="json")
    response = alice.post(f"{API}/visual-calibrations", json=body)
    assert response.status_code == 409
    assert response.json()["detail"] == "calibration capability revision is stale"
    alice.close()


def test_visual_calibration_requires_existing_capability() -> None:
    alice = _as("alice-visual-no-capability")
    try:
        response = alice.post(
            f"{API}/visual-calibrations",
            json=_request().model_dump(mode="json"),
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "capability device not found"
    finally:
        alice.close()


def test_visual_calibration_requires_existing_qualification() -> None:
    alice = _as("alice-visual-no-qualification")
    descriptor = _capability().model_dump(mode="json", by_alias=True)
    assert alice.post(f"{API}/devices", json=descriptor).status_code == 200
    try:
        response = alice.post(
            f"{API}/visual-calibrations",
            json=_request().model_dump(mode="json"),
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "qualification not found"
    finally:
        alice.close()
