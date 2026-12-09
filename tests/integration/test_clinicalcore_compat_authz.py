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

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ENGINE = "clinicalcore_compat"


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module", autouse=True)
def _cc_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    db_path = tmp_path_factory.mktemp("clinicalcore-compat-authz") / "cc.sqlite"
    db_url = sqlite_url_for_path(db_path)
    init_db(db_url)
    yield db_url


@pytest.fixture(autouse=True)
def reset_state(_cc_db: str) -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == _ENGINE).delete()
        db.commit()
    finally:
        db.close()


def _study_rows() -> set[tuple[str, str | None]]:
    """Return the (entity_id, owner) pairs of stored study rows."""
    db = get_session()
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
def owner() -> TestClient:
    return _as("investigator_alice")


@pytest.fixture
def attacker() -> TestClient:
    return _as("outsider_bob")


def _create_study(client: TestClient, study_id: str = "STUDY001") -> int:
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
    def test_attacker_id_does_not_collide_with_owner(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        assert _create_study(owner, "STUDY001") == 200
        # The owner's own duplicate collides (proving the id is registered)...
        assert _create_study(owner, "STUDY001") == 400
        # ...but the attacker registering the same id is NOT blocked: no squatting,
        # no cross-tenant existence oracle.
        assert _create_study(attacker, "STUDY001") == 200

    def test_registry_is_keyed_by_creator(self, owner: TestClient, attacker: TestClient) -> None:
        _create_study(owner, "STUDY001")
        _create_study(attacker, "STUDY001")
        # Two independent rows exist under distinct owners for the same study id
        # (the composite entity_id keeps them from colliding on the unique index).
        rows = _study_rows()
        assert ("investigator_alice:STUDY001", "investigator_alice") in rows
        assert ("outsider_bob:STUDY001", "outsider_bob") in rows

    def test_owner_can_still_reuse_id_after_attacker_squats_attempt(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        # Attacker registers first; the owner must still be able to use the id.
        assert _create_study(attacker, "SHARED") == 200
        assert _create_study(owner, "SHARED") == 200


# -----------------------------------------------------------------------------
# Consent records are confined to the recording caller
# -----------------------------------------------------------------------------


class TestConsentIsolation:
    def _record(self, client: TestClient) -> None:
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
        self._record(owner)
        # The path segment is ignored; the attacker's own consent view is empty.
        r = attacker.get("/api/v3/clinical-core/consent/check/investigator_alice/S1")
        assert r.json()["has_consent"] is False
        # The owner still sees their own.
        assert owner.get("/api/v3/clinical-core/consent/check/x/S1").json()["has_consent"] is True

    def test_attacker_cannot_withdraw_owner_consent(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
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
    def test_export_uses_caller_token_identity(self, attacker: TestClient) -> None:
        r = attacker.post(
            "/api/v3/clinical-core/export",
            json={"session_data": {"k": 1}, "format": "json"},
        )
        assert r.json()["user_id"] == "outsider_bob"
