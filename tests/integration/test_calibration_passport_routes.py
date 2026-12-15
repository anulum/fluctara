# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Calibration passport route tests
"""The passport routes are owner-scoped, revisioned and keep measured provenance server-side."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app
from tests.integration.test_visual_dose_routes import _prepare_authorities, _record_calibration

API = "/api/v1/calibration/passport"
MEASURED_AT = datetime(2026, 11, 19, 8, 0, tzinfo=UTC).isoformat()

_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_app = create_app()
_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _fresh_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "passport-route-key")
    reset_rights_store()
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield
    reset_rights_store()


def _as(user_id: str, *, personalise: bool = True) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    if personalise:
        granted = client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-PERSONALISE", "granted": True}
        )
        assert granted.status_code == 200, granted.text
        response = client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        )
        assert response.status_code == 200
    return client


def _body(key: str, revision: int, **components: Any) -> dict[str, Any]:
    return {"idempotency_key": key, "expected_revision": revision, "components": components}


def _iaf(provenance: str = "user_entered", hz: float = 10.2) -> dict[str, Any]:
    return {"iaf_hz": hz, "provenance": provenance, "measured_at": MEASURED_AT}


def test_a_passport_is_read_written_and_revised_by_its_owner_only() -> None:
    """The owner reads null, writes revision 1, revises it; another account sees nothing."""
    alice, bob = _as("alice-passport"), _as("bob-passport")
    assert alice.get(API).json() == {"passport": None}
    hearing = {
        "output_device_label": "studio headphones",
        "thresholds": [{"ear": "left", "frequency_hz": 1000.0, "threshold_dbfs": -62.5}],
        "measured_at": MEASURED_AT,
    }
    created = alice.post(API, json=_body("p.1", 0, iaf=_iaf(), hearing=hearing))
    assert created.status_code == 200, created.text
    passport = created.json()
    assert passport["schema"] == "fluctara.calibration-passport.v1"
    assert (passport["revision"], passport["calibrated_anchors"]) == (1, False)
    assert passport["components"]["hearing"]["provenance"] == "behavioral_psychophysics"
    assert alice.get(API).json() == {"passport": passport}
    assert bob.get(API).json() == {"passport": None}
    stale = alice.post(API, json=_body("p.2", 0, iaf=_iaf(hz=9.9)))
    assert stale.status_code == 409
    assert stale.json() == {"detail": "expected revision 0, current revision is 1"}
    assert alice.post(API, json=_body("p.2", 1, iaf=_iaf(hz=9.9))).json()["revision"] == 2


def test_a_client_cannot_claim_measured_provenance() -> None:
    """measured_eeg and measured_hrv_sweep are written only from the server's records."""
    alice = _as("alice-passport")
    refused = alice.post(API, json=_body("p.1", 0, iaf=_iaf("measured_eeg")))
    assert refused.status_code == 409
    assert "written by the server" in refused.json()["detail"]
    breath = {"frequency_hz": 0.1, "provenance": "measured_hrv_sweep", "measured_at": MEASURED_AT}
    assert alice.post(API, json=_body("p.2", 0, breath_resonance=breath)).status_code == 409


def test_a_display_link_must_name_an_owned_profile() -> None:
    """A display component links an instrument profile of the same account."""
    alice = _as("alice-visual")
    link = {"visual_calibration_profile_id": "visual.profile.display-1", "measured_at": MEASURED_AT}
    missing = alice.post(API, json=_body("p.1", 0, display=link))
    assert missing.status_code == 404
    _prepare_authorities(alice)
    profile = _record_calibration(alice)
    link["visual_calibration_profile_id"] = profile["input"]["profile_id"]
    linked = alice.post(API, json=_body("p.1", 0, display=link))
    assert linked.status_code == 200, linked.text
    assert linked.json()["components"]["display"]["provenance"] == "instrument_measured"


def test_the_routes_require_authentication() -> None:
    """Anonymous callers get 401."""
    anonymous = TestClient(_app)
    assert anonymous.get(API).status_code == 401
    assert anonymous.post(API, json=_body("p.1", 0)).status_code == 401
    assert anonymous.delete(API).status_code == 401


def test_writing_needs_the_personalisation_choice_and_reading_does_not() -> None:
    """Without PUR-PERSONALISE a write is refused; the owner can still read and delete."""
    carol = _as("carol-passport", personalise=False)
    refused = carol.post(API, json=_body("p.1", 0, iaf=_iaf()))
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "privacy_choice_required"
    assert refused.json()["detail"]["purpose"] == "PUR-PERSONALISE"
    assert carol.get(API).json() == {"passport": None}
    assert carol.delete(API).json() == {"deleted": False}


def test_the_owner_can_delete_the_passport() -> None:
    """Selective deletion removes the passport; a second delete reports nothing to delete."""
    alice = _as("alice-passport")
    assert alice.post(API, json=_body("p.1", 0, iaf=_iaf())).status_code == 200
    assert alice.delete(API).json() == {"deleted": True}
    assert alice.get(API).json() == {"passport": None}
    assert alice.delete(API).json() == {"deleted": False}
    assert alice.post(API, json=_body("p.2", 0, iaf=_iaf())).json()["revision"] == 1


def test_privacy_erasure_removes_the_passport() -> None:
    """The generic store adapter reaches the passport through its owner column."""
    alice = _as("alice-passport")
    assert alice.post(API, json=_body("p.1", 0, iaf=_iaf())).status_code == 200
    with _Session() as db:
        exported = GenericStoreRightsAdapter(db).process(
            RightsOperation.ACCESS, "alice-passport", "job-access"
        )
        assert "calibration_passports" in str(exported.artifact)
        GenericStoreRightsAdapter(db).process(
            RightsOperation.ERASURE, "alice-passport", "job-erase"
        )
    assert alice.get(API).json() == {"passport": None}


@pytest.mark.parametrize("replace_before_withdrawal", [True, False])
def test_withdrawal_invalidates_iaf_replays(replace_before_withdrawal: bool) -> None:
    """A regrant cannot replay an old IAF, even if the latest revision had none."""
    client = _as("passport-replay")
    saved = _body("old-alpha", 0, iaf=_iaf())
    assert client.post(API, json=saved).status_code == 200
    replacement = _body("clear-alpha", 1, iaf=None)
    if replace_before_withdrawal:
        assert client.post(API, json=replacement).status_code == 200
    consent = "/api/v1/privacy/consent"
    assert client.post(consent + "/withdraw/PUR-BIOMETRIC").json()["withdrawn"]
    assert (
        client.post(consent, json={"purpose": "PUR-BIOMETRIC", "granted": True}).status_code == 200
    )
    assert client.post(API, json=saved).status_code == 409
    if replace_before_withdrawal:
        assert client.post(API, json=replacement).status_code == 200
    assert client.get(API).json()["passport"]["components"]["iaf"] is None
