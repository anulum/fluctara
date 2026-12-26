# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A closed loop needs the biometric choice and leaves with it
"""A closed loop calibrates on and adapts to the caller's readings.

Starting a loop and ingesting a sample need ``PUR-BIOMETRIC``. Withdrawing the choice drops
the caller's loop with its baseline and signature history, and stops and drops the bridge
that drives it with the adaptation results it recorded; other accounts keep theirs.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.closedloop import compat as clc
from fluctara.intelligence import arsis_closedloop_compat as arc
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

pytestmark = pytest.mark.usefixtures("pro_members")

_CL = "/api/v2/closedloop"
_AR = "/api/v2/arsis-closedloop"
_SAMPLE = {"heart_rate": 72.0, "hrv_rmssd": 41.0, "hrv_sdnn": 49.0, "coherence": 0.52}


def _clear() -> None:
    for bridge in list(arc._bridges.values()):
        bridge.stop()
    arc._bridges.clear()
    clc._orchestrators.clear()


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Empty loop and bridge maps, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    _clear()
    yield
    _clear()
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def test_a_loop_and_its_samples_are_refused_without_the_choice() -> None:
    """Starting and ingesting answer 403 and create no loop."""
    alice = _as("loop-consent")
    for response in (
        alice.post(f"{_CL}/start", json={"initial_frequency": 10.0}),
        alice.post(f"{_CL}/ingest", json=_SAMPLE),
    ):
        assert response.status_code == 403
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert "loop-consent" not in clc._orchestrators


def test_withdrawal_drops_the_loop_and_its_bridge() -> None:
    """After a withdrawal the caller's signatures and bridge are gone; another loop stays."""
    for user_id in ("loop-withdraw", "loop-other"):
        _grant(user_id)
    alice = _as("loop-withdraw")
    bob = _as("loop-other")
    assert alice.post(f"{_CL}/start", json={"initial_frequency": 10.0}).status_code == 200
    for _ in range(3):
        assert alice.post(f"{_CL}/ingest", json=_SAMPLE).status_code == 200
    assert alice.get(f"{_CL}/history/signatures").json() != []
    assert alice.post(f"{_AR}/start").json()["status"] == "started"
    assert bob.post(f"{_CL}/start", json={"initial_frequency": 10.0}).status_code == 200
    assert bob.post(f"{_CL}/ingest", json=_SAMPLE).status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert "loop-withdraw" not in clc._orchestrators
    assert "loop-withdraw" not in arc._bridges
    assert alice.get(f"{_CL}/history/signatures").json() == []
    assert bob.get(f"{_CL}/history/signatures").json() != []
    assert alice.post(f"{_CL}/ingest", json=_SAMPLE).status_code == 403


def test_forgetting_reports_what_went_and_creates_nothing() -> None:
    """Each forgetter says 1 for a dropped loop or bridge and 0 when there was none."""
    nobody = cast("Session", None)
    assert clc.forget_closed_loop("loop-nobody", nobody) == 0
    assert arc.forget_arsis_closed_loop("loop-nobody", nobody) == 0
    assert clc._orchestrators == {} and arc._bridges == {}
    clc.create_closedloop_compat_orchestrator(owner="loop-mine").start()
    bridge = arc.get_arsis_closedloop_bridge("loop-mine")
    bridge.start()
    assert arc.forget_arsis_closed_loop("loop-mine", nobody) == 1
    assert bridge.state.enabled is False
    assert clc.forget_closed_loop("loop-mine", nobody) == 1
    assert clc._orchestrators == {} and arc._bridges == {}
