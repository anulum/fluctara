# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test SCPN frequency routes
"""Integration tests for the SCPN frequency catalogue routes."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient
from tests.unit._perf_budget import perf_budget

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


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


def test_layers_frequency_band_includes_canonical_names() -> None:
    body = _client().get("/api/v1/scpn/layers/frequency-band").json()
    names = [item["name"] for item in body["layers"]]
    assert names[0] == "Quantum Biological"
    assert names[-1] == "The Director"


def test_frequency_routes_finish_within_budget() -> None:
    c = _client()
    paths = (
        "/api/v1/scpn/solfeggio-frequencies",
        "/api/v1/scpn/schumann-resonance",
        "/api/v1/scpn/layers/frequency-band",
    )
    # Warm the routes once so the budget measures steady-state latency, not the
    # one-time import/cache cost on a cold, slow CI runner.
    for path in paths:
        c.get(path)
    start = time.perf_counter()
    for path in paths:
        c.get(path)
    elapsed = time.perf_counter() - start
    assert elapsed < perf_budget(3.0), f"frequency routes took {elapsed:.2f}s"
