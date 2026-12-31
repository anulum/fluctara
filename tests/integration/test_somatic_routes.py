# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Somatic Haptic Route Contract Tests
"""Route-level contract for the somatic haptic surface at ``/api/v1/somatic``.

Real end-to-end tests against ``create_app()`` — no mocks. The haptic compute is
delegated to the Rust ``RustSomaticEngine`` (there is no Python fallback), so the
``pattern`` / ``mapping`` success paths are pinned against the real engine and are
skipped when the compiled ``fluctara_engine`` extension is not built. The
degraded ``{"error": ...}`` contract (engine unavailable) is exercised
independently by forcing the import to fail, so both arcs of each route are
covered regardless of whether Rust is present in the running environment.

Request validation is pinned as the first line of defence: an unknown ``pattern``
and an empty ``frequencies`` list are rejected with a 422 **before** the FFI
boundary — previously they reached the engine as an unhandled ``PyValueError``
(a 500) and an ``i % 0`` panic in ``map_to_nodes`` (also a 500). ``/api/v1/somatic``
is not in ``EXEMPT_PREFIXES``; every route is bearer-guarded.
"""

from __future__ import annotations

import importlib.util
import sys

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/somatic"
_SAMPLE_RATE = 44100

_HAS_RUST = importlib.util.find_spec("fluctara_engine") is not None
_needs_rust = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine (fluctara_engine) not built")

# The production 20-node haptic suit layout, pinned in engine order.
_NODE_LABELS = [
    "Chest_L",
    "Chest_R",
    "Abs_L",
    "Abs_R",
    "Shoulder_L",
    "Shoulder_R",
    "Arm_L",
    "Arm_R",
    "Waist_L",
    "Shoulder_Back_L",
    "Shoulder_Back_R",
    "Waist_R",
    "Back_Upper_L",
    "Back_Upper_R",
    "Back_Lower_L",
    "Back_Lower_R",
    "Back_Spine_Top",
    "Back_Spine_Mid",
    "Back_Spine_Bottom",
    "Core",
]


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('somatic-user', _AUTH_SECRET)}"
    return c


class TestStatus:
    def test_status_reports_devices_and_channels(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/status")
        assert r.status_code == 200
        assert r.json() == {
            "supported_devices": ["bHaptics", "Tactot", "Apollo Neuro", "Lief"],
            "channels": 20,
        }


@_needs_rust
class TestHapticPatternRealEngine:
    @pytest.mark.parametrize("pattern", ["sine", "pulse", "wave", "impulse"])
    def test_each_waveform_reports_its_sample_count(self, client: TestClient, pattern: str) -> None:
        # signal_length is deterministic: floor(duration_s * sample_rate).
        r = client.post(
            f"{_BASE}/pattern",
            json={"pattern": pattern, "frequency_hz": 12.0, "intensity": 0.5, "duration_s": 2.0},
        )
        assert r.status_code == 200
        assert r.json() == {
            "pattern": pattern,
            "signal_length": int(2.0 * _SAMPLE_RATE),
            "sample_rate": _SAMPLE_RATE,
        }

    def test_defaults_render_five_seconds_of_sine(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/pattern", json={})
        assert r.status_code == 200
        assert r.json() == {
            "pattern": "sine",
            "signal_length": int(5.0 * _SAMPLE_RATE),
            "sample_rate": _SAMPLE_RATE,
        }


@_needs_rust
class TestNodeMappingRealEngine:
    def test_maps_frequencies_onto_the_full_node_layout(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/mapping", json={"frequencies": [6.0, 10.0, 40.0]})
        assert r.status_code == 200
        nodes = r.json()["nodes"]
        assert len(nodes) == len(_NODE_LABELS)
        # ids / indices / labels are pinned in engine order.
        assert [n["id"] for n in nodes] == [f"node_{i}" for i in range(20)]
        assert [n["index"] for n in nodes] == list(range(20))
        assert [n["label"] for n in nodes] == _NODE_LABELS
        # intensity = min(freq / 100, 1.0), frequencies cycling by index % 3.
        assert nodes[0]["intensity"] == pytest.approx(0.06, abs=1e-6)
        assert nodes[1]["intensity"] == pytest.approx(0.10, abs=1e-6)
        assert nodes[2]["intensity"] == pytest.approx(0.40, abs=1e-6)
        assert nodes[3]["intensity"] == pytest.approx(0.06, abs=1e-6)

    def test_high_frequency_intensity_is_clamped_to_one(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/mapping", json={"frequencies": [500.0]})
        assert r.status_code == 200
        nodes = r.json()["nodes"]
        assert len(nodes) == 20
        assert all(n["intensity"] == pytest.approx(1.0, abs=1e-6) for n in nodes)


class TestRequestValidation:
    def test_unknown_pattern_is_422_not_500(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/pattern", json={"pattern": "banana"})
        assert r.status_code == 422

    def test_empty_frequencies_is_422_not_panic(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/mapping", json={"frequencies": []})
        assert r.status_code == 422

    def test_more_frequencies_than_the_mapping_takes_are_422(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/mapping", json={"frequencies": [40.0] * 1025})
        assert r.status_code == 422
        assert r.json()["detail"][0]["type"] == "too_long"

    @pytest.mark.parametrize(
        "payload",
        [
            {"frequency_hz": 2000.0},  # above le=1000
            {"frequency_hz": 0.0},  # below ge=0.1
            {"intensity": 1.5},  # above le=1.0
            {"duration_s": 120.0},  # above le=60
        ],
    )
    def test_out_of_range_pattern_params_are_422(
        self, client: TestClient, payload: dict[str, float]
    ) -> None:
        r = client.post(f"{_BASE}/pattern", json=payload)
        assert r.status_code == 422


class TestEngineUnavailable:
    """The degraded contract when ``fluctara_engine`` cannot be imported."""

    def test_pattern_degrades_gracefully(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(sys.modules, "fluctara_engine", None)
        r = client.post(f"{_BASE}/pattern", json={"pattern": "sine"})
        assert r.status_code == 200
        assert r.json() == {"error": "Rust engine not available"}

    def test_mapping_degrades_gracefully(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(sys.modules, "fluctara_engine", None)
        r = client.post(f"{_BASE}/mapping", json={"frequencies": [10.0]})
        assert r.status_code == 200
        assert r.json() == {"error": "Rust engine not available"}


class TestUnauthenticated:
    def test_routes_require_a_token(self) -> None:
        anon = TestClient(create_app())
        assert anon.get(f"{_BASE}/status").status_code == 401
        assert anon.post(f"{_BASE}/pattern", json={"pattern": "sine"}).status_code == 401
        assert anon.post(f"{_BASE}/mapping", json={"frequencies": [10.0]}).status_code == 401
