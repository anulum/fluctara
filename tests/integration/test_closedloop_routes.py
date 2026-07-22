# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Closedloop Routes

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.biometrics.processing import _HAS_RUST
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import set_coordinator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client() -> TestClient:
    set_coordinator(ClosedLoopCoordinator())
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_rest_and_ws_share_one_coordinator() -> None:
    # The provider gives REST, WS and the orchestrator a single coordinator, so
    # /closedloop/status reflects adaptations made on any surface.
    import fluctara.api.v1.closedloop as rest_closedloop
    import fluctara.ws.closedloop as ws_closedloop
    from fluctara.closedloop.provider import get_coordinator

    set_coordinator(None)
    assert rest_closedloop._lazy_coordinator() is ws_closedloop._lazy_coordinator()
    assert rest_closedloop._lazy_coordinator() is get_coordinator()


@pytest.mark.skipif(
    not _HAS_RUST,
    reason="closedloop /start wires into the Rust biometrics engine; without a "
    "compiled extension the route returns its by-design 503 (asserted by the "
    "companion test_post_start_returns_503_without_rust), so the 200 success "
    "path only exists in a Rust build.",
)
def test_post_start_succeeds_with_rust() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/closedloop/start")
    assert r.status_code == 200
    assert r.json()["status"] == "started"


def test_post_start_returns_503_without_rust(monkeypatch: pytest.MonkeyPatch) -> None:
    # A no-Rust deployment: the biometrics engines /start wires into the
    # coordinator cannot construct, so the route surfaces the real 503 its
    # own ``except RuntimeError`` guard raises rather than crashing.
    monkeypatch.setattr("fluctara.biometrics.processing._HAS_RUST", False)
    client = _fresh_client()
    r = client.post("/api/v1/closedloop/start")
    assert r.status_code == 503
    assert r.json()["detail"] == "Rust engine not available"


def test_get_status() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/closedloop/status")
    assert r.status_code == 200
    assert "running" in r.json()


def test_get_history_empty() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/closedloop/history")
    assert r.status_code == 200
    assert r.json()["events"] == []


def test_post_stop() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/closedloop/stop")
    assert r.status_code == 200
    assert r.json()["status"] == "stopped"


def test_status_reports_frequency_adjustments_from_shared_coordinator() -> None:
    coordinator = ClosedLoopCoordinator(base_frequency=10.0)
    set_coordinator(coordinator)
    client = TestClient(create_app())
    token = create_token("test", _AUTH_SECRET)
    client.headers["Authorization"] = f"Bearer {token}"

    class LoopEngine:
        def evaluate_rules(self, metrics: object, elapsed: object) -> list[dict[str, object]]:
            return [
                {
                    "rule_name": "increase-frequency",
                    "param_index": 0,
                    "adjustment": 2.75,
                    "confidence": 0.91,
                }
            ]

    coordinator.configure(loop_engine=LoopEngine())
    coordinator.start()
    coordinator.on_data({"eeg_channels": [[0.1]]})

    response = client.get("/api/v1/closedloop/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["target_frequency"] == 12.75
    assert payload["frequency_adjustment_count"] == 1
