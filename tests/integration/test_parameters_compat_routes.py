# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Parameters Compat Routes Tests
"""Integration tests for the 17 /api/v3/parameters/* compat routes."""

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.api.v1.parameterscompat import summarize_band


class TestCatalogueStats:
    """Check that totals and reload receipts describe the same catalogue."""

    def test_stats(self, client: TestClient) -> None:
        """Reconcile each category with the export, presets and layer coefficients."""
        r = client.get("/api/v3/parameters/stats")
        assert r.status_code == 200
        body = r.json()
        assert body["loaded"] is True
        assert body["frequency_params"] > 0
        assert body["ccw_relevant"] > 0
        export = client.get("/api/v3/parameters/export").json()
        sessions = client.get("/api/v3/parameters/timing/sessions").json()
        layers = client.get("/api/v3/parameters/coupling/knm").json()
        assert body["frequency_params"] == len(export["frequencies"])
        assert body["timing_params"] == len(export["timing"]) + len(sessions)
        assert body["coupling_params"] == len(export["coupling"]) + len(layers)
        assert body["ccw_relevant"] == len(export["frequencies"]) + len(export["coupling"])
        assert body["total_parameters"] == sum(
            body[key] for key in ("frequency_params", "timing_params", "coupling_params")
        )

    def test_reload(self, client: TestClient) -> None:
        """Verify that reload acknowledges the same data and counts."""
        before = client.get("/api/v3/parameters/export").json()
        r = client.post("/api/v3/parameters/reload")
        assert r.status_code == 200
        assert r.json()["success"] is True
        assert client.get("/api/v3/parameters/export").json() == before
        stats = client.get("/api/v3/parameters/stats").json()
        assert r.json()["stats"] == {
            key: stats[key] for key in ("total_parameters", "ccw_relevant")
        }


class TestFrequencies:
    """Compare individual frequency records with grouped and carrier views."""

    def test_all_frequencies(self, client: TestClient) -> None:
        """Identify the alpha peak by its stable key and Hz value."""
        r = client.get("/api/v3/parameters/frequencies")
        assert r.status_code == 200
        body = r.json()
        assert "alpha_peak" in body
        assert body["alpha_peak"]["value_hz"] == 10.0

    def test_band_frequencies(self, client: TestClient) -> None:
        """Reconcile all six bands with grouped values, bounds and available shortcuts."""
        grouped = client.get("/api/v3/parameters/frequencies/entrainment").json()["bands"]
        for band in ("delta", "theta", "alpha", "beta", "gamma", "high_gamma"):
            r = client.get(f"/api/v3/parameters/frequencies/band/{band}")
            assert r.status_code == 200
            assert r.json()["band"] == band
            values = grouped[band]
            assert r.json()["frequencies"] == sorted(values)
            assert r.json()["count"] == len(values)
            assert r.json()["min_hz"] == min(values)
            assert r.json()["max_hz"] == max(values)
            if band != "high_gamma":
                assert client.get(f"/api/v3/parameters/quick/{band}").json() == values

    def test_band_case_insensitive(self, client: TestClient) -> None:
        """Normalize uppercase band names in the response."""
        r = client.get("/api/v3/parameters/frequencies/band/ALPHA")
        assert r.status_code == 200
        assert r.json()["band"] == "alpha"

    def test_band_invalid(self, client: TestClient) -> None:
        """Reject an unknown band with a client error."""
        r = client.get("/api/v3/parameters/frequencies/band/BOGUS")
        assert r.status_code == 400

    def test_band_has_min_max(self, client: TestClient) -> None:
        """Require both observed bounds for a populated alpha band."""
        r = client.get("/api/v3/parameters/frequencies/band/alpha")
        body = r.json()
        assert body["min_hz"] is not None
        assert body["max_hz"] is not None
        assert body["count"] >= 1

    def test_entrainment_frequencies(self, client: TestClient) -> None:
        """Check the aggregate count and availability of alpha entries."""
        r = client.get("/api/v3/parameters/frequencies/entrainment")
        body = r.json()
        assert "bands" in body
        assert body["total_frequencies"] > 0
        assert "alpha" in body["bands"]

    def test_carrier_frequencies(self, client: TestClient) -> None:
        """Include the recommended carrier in the available frequencies."""
        r = client.get("/api/v3/parameters/frequencies/carriers")
        body = r.json()
        assert body["recommended"] == 400.0
        assert 400.0 in body["carriers"]


class TestTimingCoupling:
    """Check timing units and the two families of coupling coefficients."""

    def test_timing_parameters(self, client: TestClient) -> None:
        """Expose ramp duration in seconds."""
        r = client.get("/api/v3/parameters/timing")
        body = r.json()
        assert "ramp_up_seconds" in body

    def test_session_durations(self, client: TestClient) -> None:
        """Keep the standard session preset at 25 minutes."""
        r = client.get("/api/v3/parameters/timing/sessions")
        body = r.json()
        assert "standard" in body
        assert body["standard"] == 25

    def test_coupling_parameters(self, client: TestClient) -> None:
        """Expose a global coefficient alongside band pairs."""
        r = client.get("/api/v3/parameters/coupling")
        body = r.json()
        assert "k_global" in body

    def test_knm_couplings(self, client: TestClient) -> None:
        """Identify the first adjacent layer pair by its one-based key."""
        r = client.get("/api/v3/parameters/coupling/knm")
        body = r.json()
        assert "k_1_2" in body
        assert body["k_1_2"] == 0.8


class TestExportAndUpdates:
    """Check the two aggregate views used by legacy clients."""

    def test_export(self, client: TestClient) -> None:
        """Include frequency, timing, coupling and band definitions in the snapshot."""
        r = client.get("/api/v3/parameters/export")
        body = r.json()
        assert "frequencies" in body
        assert "timing" in body
        assert "coupling" in body
        assert "brainwave_bands" in body

    def test_updates(self, client: TestClient) -> None:
        """Expose the alpha default in Hz."""
        r = client.get("/api/v3/parameters/updates")
        assert r.status_code == 200
        assert "alpha_peak_hz" in r.json()


class TestQuickAccess:
    """Verify the five standard shortcuts against their band limits."""

    def test_quick_alpha(self, client: TestClient) -> None:
        """Return ordered alpha frequencies within the standard range."""
        r = client.get("/api/v3/parameters/quick/alpha")
        values = r.json()
        assert all(8.0 <= v <= 13.0 for v in values)
        assert values == sorted(values)

    def test_quick_theta(self, client: TestClient) -> None:
        """Keep theta values within the four to eight Hz range."""
        r = client.get("/api/v3/parameters/quick/theta")
        values = r.json()
        assert all(4.0 <= v <= 8.0 for v in values)

    def test_quick_beta(self, client: TestClient) -> None:
        """Keep beta values within the thirteen to thirty Hz range."""
        r = client.get("/api/v3/parameters/quick/beta")
        values = r.json()
        assert all(13.0 <= v <= 30.0 for v in values)

    def test_quick_gamma(self, client: TestClient) -> None:
        """Keep gamma values within the thirty to one hundred Hz range."""
        r = client.get("/api/v3/parameters/quick/gamma")
        values = r.json()
        assert all(30.0 <= v <= 100.0 for v in values)

    def test_quick_delta(self, client: TestClient) -> None:
        """Keep delta values within the half to four Hz range."""
        r = client.get("/api/v3/parameters/quick/delta")
        values = r.json()
        assert all(0.5 <= v <= 4.0 for v in values)


class TestBandWithNoFrequencies:
    """Check band summaries on a standard-band export and the full catalogue."""

    def test_empty_band_in_standard_export(self, client: TestClient) -> None:
        """Keep null bounds when the exported standard bands exclude high gamma."""
        export = client.get("/api/v3/parameters/export").json()
        catalogue = export["frequencies"]
        standard = {
            key: row for key, row in catalogue.items() if row["band"] in export["brainwave_bands"]
        }
        assert standard
        full = client.get("/api/v3/parameters/frequencies/band/high_gamma").json()
        assert full == summarize_band("high_gamma", catalogue)
        assert full["frequencies"] == [80.0]
        body = summarize_band("high_gamma", standard)
        assert body["count"] == 0
        assert body["frequencies"] == []
        assert body["min_hz"] is None
        assert body["max_hz"] is None
