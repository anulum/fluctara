# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics Visualisation Route Contract Tests
"""Route-level contract for the cymatics surface at ``/api/v1/cymatics``.

Tests exercise the actual authenticated application and deterministic model.
Native and reference implementations share signed geometry, phase and sampling
contracts. These studies are not measured plate/fluid physics.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import cymatics as cymatics_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_BASE = "/api/v1/cymatics"


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app(), raise_server_exceptions=False)
    c.headers["Authorization"] = f"Bearer {create_token('cymatics-user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _reset_engine() -> Iterator[None]:
    # The module memoises a lazy singleton engine (resolution 128); reset it so
    # each test starts from a clean lazy state.
    cymatics_module._engine = None
    yield
    cymatics_module._engine = None


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("oscilloscope", {"frequencies": []}),
        ("lissajous", {"n_points": -1}),
        ("spectrum", {}),
    ],
)
def test_invalid_cymatic_inputs_are_rejected_before_generation(
    client: TestClient, path: str, payload: dict[str, object]
) -> None:
    """Reject absent sources and invalid point counts through the actual HTTP app."""
    response = client.post(f"{_BASE}/{path}", json=payload)
    assert response.status_code == 422


@pytest.mark.parametrize("path", ["chladni", "lissajous", "oscilloscope", "spectrum"])
def test_http_excessive_json_integer_is_a_fixed_body_refusal(client: TestClient, path: str) -> None:
    """The actual body parser refuses huge integers without reflecting interpreter errors."""
    response = client.post(
        f"{_BASE}/{path}",
        content='{"resolution":' + "9" * 5000 + "}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "There was an error parsing the body"}


class TestChladni:
    def test_default_grid_matches_the_requested_resolution(self, client: TestClient) -> None:
        body = client.post(f"{_BASE}/chladni", json={"m": 3, "n": 5}).json()
        assert body["type"] == "chladni"
        assert body["m"] == 3
        assert body["n"] == 5
        assert body["frequency"] == 440.0
        assert body["resolution"] == 64  # ChladniRequest default
        assert len(body["data"]) == 64
        assert len(body["data"][0]) == 64
        assert 0.0 <= body["nodal_fraction"] <= 1.0

    def test_custom_resolution_is_honoured(self, client: TestClient) -> None:
        body = client.post(f"{_BASE}/chladni", json={"m": 2, "n": 3, "resolution": 32}).json()
        assert body["resolution"] == 32
        assert len(body["data"]) == 32
        assert len(body["data"][0]) == 32


class TestFaraday:
    def test_default_faraday_grid(self, client: TestClient) -> None:
        body = client.post(f"{_BASE}/faraday").json()
        assert body["type"] == "faraday"
        assert body["frequency"] == 80.0
        assert body["amplitude"] == 0.8
        assert body["resolution"] == 128  # the lazy singleton's default resolution
        assert len(body["data"]) == 128
        assert len(body["data"][0]) == 128

    def test_query_params_override_defaults(self, client: TestClient) -> None:
        body = client.post(f"{_BASE}/faraday", params={"frequency": 100.0, "amplitude": 0.5}).json()
        assert body["frequency"] == 100.0
        assert body["amplitude"] == 0.5


class TestLissajous:
    def test_default_curve_is_bounded(self, client: TestClient) -> None:
        body = client.post(f"{_BASE}/lissajous", json={}).json()
        assert body["type"] == "lissajous"
        assert body["freq_x"] == 3.0
        assert body["freq_y"] == 4.0
        assert body["phase"] == 0.0
        assert len(body["x"]) == len(body["y"]) == 1000
        # A Lissajous figure of two sinusoids stays within the unit square.
        assert all(-1.01 <= v <= 1.01 for v in body["x"])
        assert all(-1.01 <= v <= 1.01 for v in body["y"])

    def test_n_points_is_honoured(self, client: TestClient) -> None:
        body = client.post(
            f"{_BASE}/lissajous",
            json={"freq_x": 5.0, "freq_y": 2.0, "n_points": 500},
        ).json()
        assert len(body["x"]) == len(body["y"]) == 500

    def test_lazy_engine_is_memoised_across_calls(self, client: TestClient) -> None:
        # The first request builds the singleton engine; the second reuses it
        # (the memoised arc of the lazy accessor). Both must return a valid curve.
        first = client.post(f"{_BASE}/lissajous", json={}).json()
        second = client.post(f"{_BASE}/lissajous", json={}).json()
        assert first["type"] == second["type"] == "lissajous"
        assert len(first["x"]) == len(second["x"]) == 1000


class TestOscilloscope:
    def test_single_tone_trace(self, client: TestClient) -> None:
        body = client.post(f"{_BASE}/oscilloscope", json={"frequencies": [440.0]}).json()
        assert body["type"] == "oscilloscope"
        assert body["frequencies"] == [440.0]
        # 50 ms at 44.1 kHz = 2205 samples.
        assert body["samples"] == 2205
        assert len(body["data"]) == 2205
        assert body["peak"] > 0.0
        assert body["rms"] > 0.0
        assert body["peak"] >= body["rms"]


class TestSpectrum:
    def test_pure_tone_peaks_at_its_frequency(self, client: TestClient) -> None:
        body = client.post(f"{_BASE}/spectrum", json={"frequencies": [440.0]}).json()
        assert body["type"] == "spectrum"
        assert len(body["frequency_bins"]) == len(body["magnitude_db"])
        assert all(f <= 20000 for f in body["frequency_bins"])
        # A 440 Hz sine's spectrum peaks at 440 Hz, normalised to 0 dB.
        assert body["peak_frequency"] == pytest.approx(440.0, abs=1.0)
        assert body["peak_magnitude_db"] == pytest.approx(0.0, abs=1e-6)


class TestScpnMapping:
    def test_layer_one_maps_to_its_chladni_mode(self, client: TestClient) -> None:
        body = client.get(f"{_BASE}/scpn/1").json()
        # layer 1 -> (m=2, n=3, base=1.0) chladni pattern via the singleton engine.
        assert body["type"] == "chladni"
        assert body["m"] == 2
        assert body["n"] == 3
        assert body["resolution"] == 128
        assert body["scpn_layer"] == 1
        assert body["phase"] == 0.0

    def test_unknown_layer_is_refused(self, client: TestClient) -> None:
        response = client.get(f"{_BASE}/scpn/99")
        assert response.status_code == 422


class TestTypesAndAuth:
    def test_types_lists_the_five_pattern_kinds(self, client: TestClient) -> None:
        body = client.get(f"{_BASE}/types").json()
        assert body == {"types": ["chladni", "faraday", "lissajous", "oscilloscope", "spectrum"]}

    def test_routes_require_authentication(self) -> None:
        anon = TestClient(create_app())
        assert anon.get(f"{_BASE}/types").status_code == 401
        assert anon.post(f"{_BASE}/chladni", json={"m": 3, "n": 5}).status_code == 401


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("chladni", {"resolution": 2**60}),
        ("chladni", {"m": True}),
        ("lissajous", {"n_points": 4097}),
        ("lissajous", {"phase": "private-probe"}),
        ("oscilloscope", {"frequencies": [10.0], "amplitudes": [1.0, 0.5]}),
        ("oscilloscope", {"frequencies": [1000.0], "sample_rate": 2000}),
        ("spectrum", {"signal": [0.0]}),
        ("spectrum", {"signal": [0.0, 33.0]}),
        ("spectrum", {"signal": [0.0, 0.0], "frequencies": [1.0]}),
    ],
)
def test_rest_bounded_inputs_refuse_with_422(
    client: TestClient, path: str, payload: dict[str, object]
) -> None:
    """Reject malformed typed/source inputs through the actual HTTP boundary."""
    assert client.post(f"{_BASE}/{path}", json=payload).status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"amplitude": -0.1},
        {"viscosity": -0.1},
        {"viscosity": "nan"},
        {"frequency": "inf"},
        {"frequency": -1.0},
        {"resolution": 257},
    ],
)
def test_faraday_query_validation_refuses_before_generation(
    client: TestClient, params: dict[str, str | int | float | bool | None]
) -> None:
    """The query-style endpoint receives the same finite/range contract."""
    response = client.post(f"{_BASE}/faraday", params=params)
    assert response.status_code == 422


def test_http_explicit_silence_and_exact_clock(client: TestClient) -> None:
    """Actual HTTP payloads preserve source, null silent peak and declared sample rate."""
    silent = client.post(f"{_BASE}/spectrum", json={"signal": [0.0] * 16, "sample_rate": 16})
    assert silent.status_code == 200
    body = silent.json()
    assert body["peak_frequency"] is None
    assert body["magnitude_db"] == [-240.0] * 9
    assert body["source"] == "supplied_signal"
    assert body["implementation"] == "python-numpy"
    trace = client.post(
        f"{_BASE}/oscilloscope",
        json={"frequencies": [4.0], "sample_rate": 16, "duration_ms": 1000.0},
    )
    assert trace.status_code == 200
    assert trace.json()["samples"] == 16
    assert trace.json()["data"][1] == 1.0


def test_http_geometric_known_values_and_amplitude(client: TestClient) -> None:
    """The authenticated routes expose the documented signed and phase semantics."""
    grid = client.post(f"{_BASE}/chladni", json={"m": 2, "n": 3, "resolution": 9}).json()
    assert grid["data"][0][-1] == 1.0
    assert grid["data"][-1][0] == -1.0
    assert grid["model_version"] == "fluctara.cymatics.v2"
    field = client.post(
        f"{_BASE}/faraday", params={"frequency": 0.0, "amplitude": 0.25, "resolution": 9}
    ).json()
    assert field["data"][0][0] == 0.25
    quiet = client.post(f"{_BASE}/faraday", params={"amplitude": 0.0}).json()
    assert all(v == 0.0 for row in quiet["data"] for v in row)
    curve = client.post(
        f"{_BASE}/lissajous",
        json={"freq_x": 1.0, "freq_y": 1.0, "phase_offset": 1.5707963267948966, "n_points": 5},
    ).json()
    assert curve["x"][0] == curve["x"][-1] == 1.0
    assert curve["y"][1] == 1.0
    assert client.get(f"{_BASE}/scpn/1").json()["phase_applied"] is False
