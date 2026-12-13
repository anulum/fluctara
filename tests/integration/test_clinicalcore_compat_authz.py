# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Core Compat Study-Namespace Authorisation Tests
"""Two-real-token authorisation tests for /api/v3/clinical-core/*.

The clinical-core surface registers research studies under a caller-chosen study
id. Ported from the single-user CCW standalone, the registry was a single global
namespace, so one investigator could squat another's study id (denying its use)
and could probe — through the "Study already exists" collision — which ids were
already registered across the tenant. Consent is keyed per caller and was already
isolated; these tests lock that in alongside the study-namespace fix.

The tests drive an owner and a separate attacker (two distinct bearer tokens) and
assert study ids are namespaced per creator (the attacker's identical id neither
collides with nor reveals the owner's) and that one caller's consent is invisible
to another.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import AuditEntry, GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from tests.clinicalcore_support import clinical_db as clinical_db

_ENGINE = "clinicalcore_compat"


@pytest.fixture(autouse=True)
def reset_state(clinical_db: sessionmaker[Session]) -> None:
    """Clear only the module's isolated clinical records and audit events between cases."""
    with clinical_db.begin() as db:
        db.query(GenericStore).filter(GenericStore.engine == _ENGINE).delete()
        db.query(AuditEntry).delete()


def _as(app: FastAPI, user_id: str) -> TestClient:
    """Create a fresh authenticated client on the shared application."""
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, get_auth_secret())}"
    return c


def _study_rows(sessions: sessionmaker[Session]) -> set[tuple[str, str | None]]:
    """Return the (entity_id, owner) pairs of stored study rows."""
    db = sessions()
    try:
        rows = (
            db.query(GenericStore)
            .filter(GenericStore.engine == _ENGINE, GenericStore.entity_type == "study")
            .all()
        )
        return {(r.entity_id, r.user_id) for r in rows}
    finally:
        db.close()


@pytest.fixture
def owner(app: FastAPI) -> TestClient:
    """Represent the account that owns the original study."""
    return _as(app, "investigator_alice")


@pytest.fixture
def attacker(app: FastAPI) -> TestClient:
    """Represent a second account with its own study namespace."""
    return _as(app, "outsider_bob")


def _create_study(client: TestClient, study_id: str = "STUDY001") -> int:
    """Submit a named study and return the HTTP status."""
    value: int = client.post(
        "/api/v3/clinical-core/studies/create",
        json={
            "study_id": study_id,
            "title": "Confidential Study",
            "principal_investigator": "Dr Alice",
            "institution": "Oxford",
            "irb_number": "IRB-123",
        },
    ).status_code
    return value


# -----------------------------------------------------------------------------
# The study id namespace is scoped per creator
# -----------------------------------------------------------------------------


class TestStudyNamespaceIsolation:
    """Verify that study IDs are unique within an account."""

    def test_attacker_id_does_not_collide_with_owner(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        """Reject a duplicate only for its original creator."""
        assert _create_study(owner, "STUDY001") == 200
        # The owner's own duplicate collides (proving the id is registered)...
        assert _create_study(owner, "STUDY001") == 400
        # ...but the attacker registering the same id is NOT blocked: no squatting,
        # no cross-tenant existence oracle.
        assert _create_study(attacker, "STUDY001") == 200

    def test_registry_is_keyed_by_creator(
        self, clinical_db: sessionmaker[Session], owner: TestClient, attacker: TestClient
    ) -> None:
        """Check that identical study IDs persist under separate owner keys."""
        _create_study(owner, "STUDY001")
        _create_study(attacker, "STUDY001")
        # Two independent rows exist under distinct owners for the same study id
        # (the composite entity_id keeps them from colliding on the unique index).
        rows = _study_rows(clinical_db)
        assert ("investigator_alice:STUDY001", "investigator_alice") in rows
        assert ("outsider_bob:STUDY001", "outsider_bob") in rows

    def test_owner_can_still_reuse_id_after_attacker_squats_attempt(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        """Allow either investigator to register a shared ID first."""
        assert _create_study(attacker, "SHARED") == 200
        assert _create_study(owner, "SHARED") == 200


# -----------------------------------------------------------------------------
# Consent records are confined to the recording caller
# -----------------------------------------------------------------------------


class TestConsentIsolation:
    """Verify that consent follows the authenticated account."""

    def _record(self, client: TestClient) -> None:
        """Record a consent through the supplied account's client."""
        client.post(
            "/api/v3/clinical-core/consent/record",
            json={
                "study_id": "S1",
                "consent_version": "1.0",
                "consent_text": "I consent to the study.",
            },
        )

    def test_attacker_cannot_see_owner_consent(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        """Keep another account's consent out of the caller's status."""
        self._record(owner)
        # The path segment is ignored; the attacker's own consent view is empty.
        r = attacker.get("/api/v3/clinical-core/consent/check/investigator_alice/S1")
        assert r.json()["has_consent"] is False
        # The owner still sees their own.
        assert owner.get("/api/v3/clinical-core/consent/check/x/S1").json()["has_consent"] is True

    def test_attacker_cannot_withdraw_owner_consent(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        """Leave the original consent active after a different account requests withdrawal."""
        self._record(owner)
        # The attacker has no consent of their own to withdraw.
        assert (
            attacker.post("/api/v3/clinical-core/consent/withdraw/investigator_alice/S1").json()[
                "success"
            ]
            is False
        )
        # The owner's consent survives the attacker's attempt.
        assert owner.get("/api/v3/clinical-core/consent/check/x/S1").json()["has_consent"] is True


# -----------------------------------------------------------------------------
# Export reflects the caller's own identity, never a foreign one
# -----------------------------------------------------------------------------


class TestExportIdentity:
    """Check the account named in export receipts."""

    def test_export_uses_caller_token_identity(self, attacker: TestClient) -> None:
        """Derive the receipt owner from the current authenticated account."""
        r = attacker.post(
            "/api/v3/clinical-core/export",
            json={"session_data": {"k": 1}, "format": "json"},
        )
        assert r.json()["user_id"] == "outsider_bob"
