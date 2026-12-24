# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Clinical Authorisation
"""Cross-account authorisation tests for the clinical outcome surface.

A recorded outcome carries a person's sensitive clinical data — their EVS
grade, HRV metrics and band powers from a protocol session — so it is
private to the authenticated user who recorded it. These tests prove,
with two real bearer tokens, that an outcome recorded by one user does
not appear in another's list, compliance summary, or FHIR read, that a
foreign outcome id is refused byte-identically to a missing one, and that
every route requires a token.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.clinical as clinical_mod
from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _isolated_outcomes() -> Iterator[None]:
    """Keep each caller's outcomes local to this test, including a cold start."""
    previous = clinical_mod._tracker
    clinical_mod._tracker = OutcomeTracker(":memory:")
    try:
        yield
    finally:
        clinical_mod.reset_outcome_tracker()
        clinical_mod._tracker = previous


def _client(app: FastAPI, uid: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


def _readings(protocol_id: str, grade: str) -> dict[str, object]:
    return {
        "protocol_id": protocol_id,
        "duration_s": 600.0,
        "evs_grade": grade,
        "evs_avg": 82.0,
        "hrv_metrics": {"rmssd": 44.0, "lf_hf": 1.2},
    }


def _record(client: TestClient, protocol_id: str = "ptsd_relief", grade: str = "A") -> str:
    r = client.post("/api/v1/clinical/record", json=_readings(protocol_id, grade))
    assert r.status_code == 200
    return cast("str", r.json()["session_id"])


def test_record_binds_owner_and_list_is_scoped(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """alice's recorded outcome is visible to her, invisible to bob."""
    grant_biometrics("alice")
    alice = _client(app, "alice")
    bob = _client(app, "bob")
    sid = _record(alice)

    own = alice.get("/api/v1/clinical/outcomes").json()["outcomes"]
    assert [o["session_id"] for o in own] == [sid]
    assert own[0]["evs_grade"] == "A"
    assert own[0]["hrv_metrics"] == {"rmssd": 44.0, "lf_hf": 1.2}

    assert bob.get("/api/v1/clinical/outcomes").json()["outcomes"] == []


def test_foreign_fhir_is_missing_byte_parity(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """bob cannot read alice's FHIR observation; foreign == missing."""
    grant_biometrics("alice")
    alice = _client(app, "alice")
    bob = _client(app, "bob")
    sid = _record(alice)

    # The owner reads her own observation.
    own = alice.get(f"/api/v1/clinical/fhir/{sid}")
    assert own.status_code == 200
    assert own.json()["resourceType"] == "Observation"

    foreign = bob.get(f"/api/v1/clinical/fhir/{sid}")
    missing = bob.get("/api/v1/clinical/fhir/absent0000000000")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.content == missing.content
    assert foreign.json() == missing.json() == {"detail": "Session not found"}


def test_compliance_is_scoped_to_caller(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """The compliance summary counts only the caller's own outcomes."""
    grant_biometrics("alice")
    alice = _client(app, "alice")
    bob = _client(app, "bob")
    _record(alice, grade="A")
    _record(alice, grade="B")

    alice_summary = alice.get("/api/v1/clinical/compliance").json()
    assert alice_summary["total_sessions"] == 2
    assert alice_summary["grade_distribution"] == {"A": 1, "B": 1}

    bob_summary = bob.get("/api/v1/clinical/compliance").json()
    assert bob_summary["total_sessions"] == 0
    assert bob_summary["grade_distribution"] == {}


def test_two_owners_are_isolated(app: FastAPI, grant_biometrics: Callable[[str], None]) -> None:
    """Each owner sees only their own records across list and compliance."""
    grant_biometrics("alice")
    alice = _client(app, "alice")
    bob = _client(app, "bob")
    _record(alice, protocol_id="alice_protocol")
    refused = bob.post("/api/v1/clinical/record", json=_readings("bob_protocol", "A"))
    assert refused.status_code == 403
    assert refused.json()["detail"]["reason"] == "missing_grant"
    assert bob.get("/api/v1/clinical/outcomes").json()["outcomes"] == []
    grant_biometrics("bob")
    bob_sid = _record(bob, protocol_id="bob_protocol")

    alice_list = alice.get("/api/v1/clinical/outcomes").json()["outcomes"]
    assert {o["protocol_id"] for o in alice_list} == {"alice_protocol"}

    # bob reads his own by id, but not alice's.
    assert bob.get(f"/api/v1/clinical/fhir/{bob_sid}").status_code == 200
    assert bob.get("/api/v1/clinical/compliance").json()["total_sessions"] == 1


def test_lazy_tracker_initialises_from_cold_state() -> None:
    """With no pre-seeded tracker the route lazily builds the store on first access."""
    clinical_mod.reset_outcome_tracker()
    cold_app = create_app()
    client = _client(cold_app, "alice")
    r = client.get("/api/v1/clinical/compliance")
    assert r.status_code == 200
    assert r.json()["total_sessions"] == 0
    assert clinical_mod._tracker is not None


def test_unauthenticated_routes_reject(app: FastAPI) -> None:
    """Every clinical route requires a token; none is silently open."""
    anon = TestClient(app)
    assert (
        anon.post(
            "/api/v1/clinical/record", json={"protocol_id": "p", "duration_s": 1.0}
        ).status_code
        == 401
    )
    assert anon.get("/api/v1/clinical/outcomes").status_code == 401
    assert anon.get("/api/v1/clinical/compliance").status_code == 401
    assert anon.get("/api/v1/clinical/fhir/anyid").status_code == 401
