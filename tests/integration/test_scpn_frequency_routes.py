# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test SCPN frequency routes
"""Integration tests for the SCPN frequency catalogue routes."""

from __future__ import annotations

import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.scpn as scpn_mod
from fluctara.platform.auth import create_token
from fluctara.scpn.bridge import StochasticSCPNBridge
from fluctara.scpn.knowledge import KnowledgeStore
from fluctara.server import _AUTH_SECRET, create_app
from tests.request_cost_support import request_cost
from tests.unit._perf_budget import perf_budget

pytestmark = pytest.mark.usefixtures("pro_members")


def _client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('scpn_freq_test', _AUTH_SECRET)}"
    return c


def test_solfeggio_frequencies_returns_canonical_set() -> None:
    body = _client().get("/api/v1/scpn/solfeggio-frequencies").json()
    assert body["count"] == 9
    assert body["frequencies"] == [174.0, 285.0, 396.0, 417.0, 528.0, 639.0, 741.0, 852.0, 963.0]


def test_solfeggio_frequencies_contains_healing_values() -> None:
    body = _client().get("/api/v1/scpn/solfeggio-frequencies").json()
    assert 528.0 in body["frequencies"]
    assert 963.0 in body["frequencies"]


def test_schumann_resonance_returns_harmonics() -> None:
    body = _client().get("/api/v1/scpn/schumann-resonance").json()
    assert body["fundamental_hz"] == 7.83
    assert body["count"] == 5
    assert body["harmonics"][0] == 7.83
    assert body["harmonics"][-1] == 33.8


def test_schumann_resonance_is_sorted() -> None:
    body = _client().get("/api/v1/scpn/schumann-resonance").json()
    assert body["harmonics"] == sorted(body["harmonics"])


def test_layers_frequency_band_returns_sixteen_layers() -> None:
    body = _client().get("/api/v1/scpn/layers/frequency-band").json()
    assert body["count"] == 16
    assert len(body["layers"]) == 16


def test_layers_frequency_band_classifies_known_layers() -> None:
    body = _client().get("/api/v1/scpn/layers/frequency-band").json()
    layers = {item["layer"]: item for item in body["layers"]}
    assert layers[1]["band"] == "delta"
    assert layers[2]["band"] == "gamma"
    assert layers[6]["band"] == "theta"
    assert layers[16]["band"] == "delta"

    stoch_client = _client()
    scpn_mod.set_account_bridge("scpn_freq_test", StochasticSCPNBridge(seed=7), source="stochastic")
    try:
        assert stoch_client.post("/api/v1/scpn/step", params={"n_steps": 2}).status_code == 200
        before_state = stoch_client.get("/api/v1/scpn/state").json()
        assert before_state["step_count"] == 2
        refused_reset = stoch_client.post("/api/v1/scpn/reset")
        assert (refused_reset.status_code, refused_reset.json()) == (
            501,
            {"detail": "Reset is not available for this SCPN bridge"},
        )
        after_state = stoch_client.get("/api/v1/scpn/state").json()
        assert after_state["step_count"] == 2
        assert after_state["theta"] == before_state["theta"]
    finally:
        scpn_mod.clear_scpn_bridges()


def test_layers_frequency_band_includes_canonical_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = _client().get("/api/v1/scpn/layers/frequency-band").json()
    names = [item["name"] for item in body["layers"]]
    assert names[0] == "Quantum Biological"
    assert names[-1] == "The Director"

    saved_store = scpn_mod._store
    monkeypatch.setattr(scpn_mod, "_store", None)
    real_store_cls = KnowledgeStore
    first_entered = threading.Event()
    release_first = threading.Event()
    b_started = threading.Event()
    call_lock = threading.Lock()
    calls: list[int] = []
    results: dict[str, KnowledgeStore] = {}

    def _blocking_store_factory() -> KnowledgeStore:
        with call_lock:
            calls.append(1)
            call_no = len(calls)
        if call_no == 1:
            first_entered.set()
            assert release_first.wait(timeout=120)
        return real_store_cls()

    def _run_a() -> None:
        results["a"] = scpn_mod._get_store()

    def _run_b() -> None:
        b_started.set()
        results["b"] = scpn_mod._get_store()

    monkeypatch.setattr(scpn_mod, "KnowledgeStore", _blocking_store_factory)
    thread_a = threading.Thread(target=_run_a, name="scpn-store-a")
    thread_b = threading.Thread(target=_run_b, name="scpn-store-b")
    try:
        thread_a.start()
        assert first_entered.wait(timeout=120)
        thread_b.start()
        assert b_started.wait(timeout=120)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            fb = sys._current_frames().get(thread_b.ident or -1)
            if not thread_b.is_alive() or (fb is not None and fb.f_code.co_name == "_get_store"):
                break
            time.sleep(0.001)
        time.sleep(0.02)
        release_first.set()
        thread_a.join(timeout=120)
        thread_b.join(timeout=120)
        assert not thread_a.is_alive()
        assert not thread_b.is_alive()
        assert len(calls) == 1
        assert results["a"] is results["b"]
    finally:
        release_first.set()
        for worker in (thread_a, thread_b):
            if worker.is_alive():
                worker.join(timeout=120)
        scpn_mod._store = saved_store


def test_frequency_routes_finish_within_budget() -> None:
    c = _client()
    paths = (
        "/api/v1/scpn/solfeggio-frequencies",
        "/api/v1/scpn/schumann-resonance",
        "/api/v1/scpn/layers/frequency-band",
    )
    # Warm the routes once so the budget measures steady requests, not the
    # one-time import/cache cost on a cold, slow CI runner.
    for path in paths:
        c.get(path)
    with request_cost() as cost:
        answers = [c.get(path) for path in paths]
    assert [answer.status_code for answer in answers] == [200, 200, 200]
    assert cost.waited_for == []
    assert cost.processor_seconds < perf_budget(3.0), (
        f"frequency routes used {cost.processor_seconds:.2f}s"
    )
