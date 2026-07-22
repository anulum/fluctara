# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Certification Compat Trial-Ownership Authorisation Tests
"""Two-real-token authorisation tests for /api/v3/clinical-cert/*.

The clinical-certification surface (regulatory submissions and in-memory clinical
trials with enrolment and adverse-event counters) was ported from the single-user
CCW standalone with no owner concept and no caller identity. Trial ids are random,
but unguessability is not authorisation: any authenticated caller who learned a
trial id could read its metrics and tamper with its enrolment and adverse-event
counters, corrupting another investigator's trial integrity; the status endpoint
also leaked a tenant-wide activity count.

These tests drive an owner and a separate attacker (two distinct bearer tokens)
and assert cross-investigator reads are refused (404 for trial metrics — identical
to a missing id), tampering is refused (enrol folded into the contract's 400,
adverse-event into its 404) with the owner's counters left untouched, the status
counts are scoped to the caller, and the owner's own access still works.
"""

from __future__ import annotations

from typing import cast

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.clinicalcertcompat as cc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cc_module._submissions.clear()
    cc_module._trials.clear()
    cc_module._trial_owners.clear()
    cc_module._submission_owners.clear()


@pytest.fixture
def owner() -> TestClient:
    return _as("sponsor_alice")


@pytest.fixture
def attacker() -> TestClient:
    return _as("outsider_bob")


def _create_trial(client: TestClient, template: str = "efficacy_study") -> str:
    value: str = client.post(
        "/api/v3/clinical-cert/trials",
        json={
            "template": template,
            "sponsor": "Anulum",
            "principal_investigator": "Dr Alice",
            "sites": [{"name": "Site A", "city": "Oxford"}],
        },
    ).json()["trial_id"]
    return value


def _enrolment(client: TestClient, trial_id: str) -> int:
    return cast(
        "int", client.get(f"/api/v3/clinical-cert/trials/{trial_id}/metrics").json()["enrollment"]
    )


def _adverse_events(client: TestClient, trial_id: str) -> int:
    return cast(
        "int",
        client.get(f"/api/v3/clinical-cert/trials/{trial_id}/metrics").json()["adverse_events"],
    )


# -----------------------------------------------------------------------------
# Confidentiality — the attacker cannot read another investigator's trial
# -----------------------------------------------------------------------------


class TestAttackerCannotReadTrial:
    def test_attacker_cannot_read_metrics(self, owner: TestClient, attacker: TestClient) -> None:
        tid = _create_trial(owner)
        assert attacker.get(f"/api/v3/clinical-cert/trials/{tid}/metrics").status_code == 404

    def test_non_owned_trial_is_indistinguishable_from_missing(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        tid = _create_trial(owner)
        foreign = attacker.get(f"/api/v3/clinical-cert/trials/{tid}/metrics")
        missing = attacker.get("/api/v3/clinical-cert/trials/trial_missing/metrics")
        assert foreign.status_code == missing.status_code == 404

    def test_owner_still_reads_own_metrics(self, owner: TestClient) -> None:
        tid = _create_trial(owner)
        r = owner.get(f"/api/v3/clinical-cert/trials/{tid}/metrics")
        assert r.status_code == 200
        assert r.json()["target_enrollment"] == 60


# -----------------------------------------------------------------------------
# Integrity — the attacker cannot tamper with another investigator's trial
# -----------------------------------------------------------------------------


class TestAttackerCannotTamper:
    def test_attacker_cannot_enrol(self, owner: TestClient, attacker: TestClient) -> None:
        tid = _create_trial(owner)
        r = attacker.post(
            f"/api/v3/clinical-cert/trials/{tid}/enroll",
            json={"participant_id": "planted", "consent_date": "2026-04-01", "demographics": {}},
        )
        assert r.status_code == 400
        # The owner's trial enrolment counter is untouched.
        assert _enrolment(owner, tid) == 0

    def test_attacker_cannot_report_adverse_event(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        tid = _create_trial(owner)
        r = attacker.post(
            f"/api/v3/clinical-cert/trials/{tid}/adverse-event",
            json={
                "participant_id": "planted",
                "event_type": "planted",
                "severity": "severe",
                "description": "fabricated",
                "onset_date": "2026-04-02",
            },
        )
        assert r.status_code == 404
        # The owner's adverse-event counter is untouched.
        assert _adverse_events(owner, tid) == 0

    def test_owner_tamper_free_counters_after_attacker_attempts(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        tid = _create_trial(owner)
        owner.post(
            f"/api/v3/clinical-cert/trials/{tid}/enroll",
            json={"participant_id": "P1", "consent_date": "2026-04-01", "demographics": {}},
        )
        attacker.post(
            f"/api/v3/clinical-cert/trials/{tid}/enroll",
            json={"participant_id": "planted", "consent_date": "2026-04-01", "demographics": {}},
        )
        # Only the owner's single genuine enrolment is counted.
        assert _enrolment(owner, tid) == 1


# -----------------------------------------------------------------------------
# Status counts are scoped to the caller
# -----------------------------------------------------------------------------


class TestStatusScoping:
    def test_status_counts_exclude_foreign_records(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _create_trial(owner)
        owner.post(
            "/api/v3/clinical-cert/regulatory/submission",
            json={"region": "fda", "device_class": "class_ii", "submission_type": "510k"},
        )
        # The attacker owns nothing.
        attacker_status = attacker.get("/api/v3/clinical-cert/status").json()
        assert attacker_status["total_trials"] == 0
        assert attacker_status["total_submissions"] == 0
        # The owner sees their own.
        owner_status = owner.get("/api/v3/clinical-cert/status").json()
        assert owner_status["total_trials"] == 1
        assert owner_status["total_submissions"] == 1


# -----------------------------------------------------------------------------
# Static reference data remains readable by any caller (not a defect)
# -----------------------------------------------------------------------------


class TestSharedReferenceDataUnaffected:
    def test_attacker_may_read_static_catalogues(self, attacker: TestClient) -> None:
        assert attacker.get("/api/v3/clinical-cert/roadmap").status_code == 200
        assert attacker.get("/api/v3/clinical-cert/trials/templates").status_code == 200
        assert attacker.get("/api/v3/clinical-cert/insurance/codes").status_code == 200

    def test_attacker_may_create_own_trial(self, attacker: TestClient) -> None:
        # Ownership binds on create; the attacker can still run their own trials.
        tid = _create_trial(attacker, template="safety_study")
        assert attacker.get(f"/api/v3/clinical-cert/trials/{tid}/metrics").status_code == 200
