# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Parameters Compat Routes Tests
"""Integration tests for the 17 /api/v3/parameters/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestCatalogueStats:
    def test_stats(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/stats")
        assert r.status_code == 200
        body = r.json()
        assert body["loaded"] is True
        assert body["frequency_params"] > 0
        assert body["ccw_relevant"] > 0

    def test_reload(self, client: TestClient) -> None:
        r = client.post("/api/v3/parameters/reload")
        assert r.status_code == 200
        assert r.json()["success"] is True


class TestFrequencies:
    def test_all_frequencies(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/frequencies")
        assert r.status_code == 200
        body = r.json()
        assert "alpha_peak" in body
        assert body["alpha_peak"]["value_hz"] == 10.0

    def test_band_frequencies(self, client: TestClient) -> None:
        for band in ("delta", "theta", "alpha", "beta", "gamma", "high_gamma"):
            r = client.get(f"/api/v3/parameters/frequencies/band/{band}")
            assert r.status_code == 200
            assert r.json()["band"] == band

    def test_band_case_insensitive(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/frequencies/band/ALPHA")
        assert r.status_code == 200
        assert r.json()["band"] == "alpha"

    def test_band_invalid(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/frequencies/band/BOGUS")
        assert r.status_code == 400

    def test_band_has_min_max(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/frequencies/band/alpha")
        body = r.json()
        assert body["min_hz"] is not None
        assert body["max_hz"] is not None
        assert body["count"] >= 1

    def test_entrainment_frequencies(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/frequencies/entrainment")
        body = r.json()
        assert "bands" in body
        assert body["total_frequencies"] > 0
        assert "alpha" in body["bands"]

    def test_carrier_frequencies(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/frequencies/carriers")
        body = r.json()
        assert body["recommended"] == 400.0
        assert 400.0 in body["carriers"]


class TestTimingCoupling:
    def test_timing_parameters(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/timing")
        body = r.json()
        assert "ramp_up_seconds" in body

    def test_session_durations(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/timing/sessions")
        body = r.json()
        assert "standard" in body
        assert body["standard"] == 25

    def test_coupling_parameters(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/coupling")
        body = r.json()
        assert "k_global" in body

    def test_knm_couplings(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/coupling/knm")
        body = r.json()
        assert "k_1_2" in body
        assert body["k_1_2"] == 0.8


class TestExportAndUpdates:
    def test_export(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/export")
        body = r.json()
        assert "frequencies" in body
        assert "timing" in body
        assert "coupling" in body
        assert "brainwave_bands" in body

    def test_updates(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/updates")
        assert r.status_code == 200
        assert "alpha_peak_hz" in r.json()


class TestQuickAccess:
    def test_quick_alpha(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/quick/alpha")
        values = r.json()
        assert all(8.0 <= v <= 13.0 for v in values)
        assert values == sorted(values)

    def test_quick_theta(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/quick/theta")
        values = r.json()
        assert all(4.0 <= v <= 8.0 for v in values)

    def test_quick_beta(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/quick/beta")
        values = r.json()
        assert all(13.0 <= v <= 30.0 for v in values)

    def test_quick_gamma(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/quick/gamma")
        values = r.json()
        assert all(30.0 <= v <= 100.0 for v in values)

    def test_quick_delta(self, client: TestClient) -> None:
        r = client.get("/api/v3/parameters/quick/delta")
        values = r.json()
        assert all(0.5 <= v <= 4.0 for v in values)


class TestBandWithNoFrequencies:
    """Cover the min_hz/max_hz = None branch when a band has zero entries."""

    def test_empty_band_via_direct_patch(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import fluctara.api.v1.parameterscompat as params_module

        # Patch frequency catalogue to exclude any high_gamma entries
        original = dict(params_module._FREQUENCY_CATALOGUE)
        filtered = {k: v for k, v in original.items() if v["band"] != "high_gamma"}
        monkeypatch.setattr(params_module, "_FREQUENCY_CATALOGUE", filtered)
        r = client.get("/api/v3/parameters/frequencies/band/high_gamma")
        body = r.json()
        assert body["count"] == 0
        assert body["min_hz"] is None
        assert body["max_hz"] is None
