# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withdrawing the biometric choice drops the compiled Kuramoto program
"""Withdrawing ``PUR-BIOMETRIC`` drops the account's compiled Kuramoto program.

A compiled program can carry the calibration passport's measured anchors and connectivity
weights from recordings; after the withdrawal the compiled layer view falls back to the 16
UPDE layers. A UPDE simulation bridge carries no reading and keeps its steps; it needs the
compiled engine, so that test is defined only where it is installed. An orchestrated session
that ends without a record also empties the telemetry its instance held.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.api.v1.scpn as scpn_module
import fluctara.scpn.bridge as scpn_bridge
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.models import SessionGoal, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

pytestmark = pytest.mark.usefixtures("pro_members")

_WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"
_LAYERS = "/api/v1/scpn/layers/frequency-band"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """The application on a private in-memory database and rights store."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "scpn-withdrawal-passport-key")
    reset_rights_store()
    scpn_module.clear_scpn_bridges()
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _override_db() -> Iterator[Any]:
        with session_factory() as db:
            yield db

    application = create_app()
    application.dependency_overrides[get_db] = _override_db
    yield application
    scpn_module.clear_scpn_bridges()
    reset_rights_store()


def _granted(app: Any, user_id: str) -> TestClient:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def test_withdrawal_drops_the_compiled_program(app: Any) -> None:
    """The compiled layer view returns to the 16 UPDE layers after the withdrawal."""
    alice = _granted(app, "scpn-compiled-withdraw")
    assert alice.post("/api/v1/scpn/compile", json={"iaf_hz": 9.5, "seed": 3}).status_code == 200
    compiled = alice.get(_LAYERS, params={"mode": "compiled"}).json()
    assert compiled["layers"][0]["name"] == "auditory_a1_left"

    assert alice.post(_WITHDRAW).json() == {"withdrawn": True}

    fallback = alice.get(_LAYERS, params={"mode": "compiled"}).json()
    assert fallback["count"] == 16
    assert fallback["layers"][0]["name"] != "auditory_a1_left"


def test_an_account_without_a_bridge_has_nothing_to_drop() -> None:
    """No program is compiled for an unknown account, so nothing is dropped."""
    assert scpn_module.forget_compiled_bridge("scpn-nobody", cast("Session", None)) == 0


if scpn_bridge._HAS_RUST:

    def test_a_simulation_bridge_keeps_its_steps(app: Any) -> None:
        """A UPDE bridge carries no reading, so the withdrawal leaves its steps in place."""
        bob = _granted(app, "scpn-simulation-kept")
        assert bob.post("/api/v1/scpn/step", params={"n_steps": 7}).status_code == 200
        steps = bob.get("/api/v1/scpn/state").json()["step_count"]
        assert steps > 0

        assert bob.post(_WITHDRAW).json() == {"withdrawn": True}

        assert bob.get("/api/v1/scpn/state").json()["step_count"] == steps


def test_ending_a_session_without_a_record_empties_its_telemetry() -> None:
    """An instance still held elsewhere shows no telemetry or EVS statistics afterwards."""
    orchestrator = SessionOrchestrator(account_id="ended-unrecorded")
    orchestrator.start(StartSessionRequest(goal=SessionGoal.RELAX))
    orchestrator.tick({"hr_rr": 820.0})
    assert orchestrator.telemetry()

    orchestrator.end_without_record()

    assert orchestrator.telemetry() == []
    status = orchestrator.status()
    assert (status["state"], status["telemetry_count"], status["evs_avg"]) == ("idle", 0, 0.0)
