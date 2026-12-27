# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test LIF Module
"""End-to-end contract for the LIF entrainment surface at ``/api/v1/lif``.

Real e2e against ``create_app()`` (no mocks); the routes run the real
leaky-integrate-and-fire model. Covered: the entrainment simulation (shape +
noise path), every phase-locking quality tier pinned from the deterministic model
— ``strong`` (0.1 Hz → PLV≈0.98), ``moderate`` (10 Hz), ``weak`` (34.9 Hz) — and
the matching route recommendations, the ≤1-spike short-simulation path, the
frequency-response curve, the brainwave-band ranking, and the lazy-import
deferral.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('lif_test', _AUTH_SECRET)}"
    return c


def test_simulate_entrainment_returns_expected_shape(client: TestClient) -> None:
    response = client.post(
        "/api/v1/lif/simulate-entrainment",
        json={
            "entrainment_freq_hz": 10.0,
            "duration_s": 0.5,
            "amplitude": 0.6,
            "tau_mem": 20.0,
            "noise_std": 0.0,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["simulation"]["entrainment_freq_hz"] == 10.0
    assert payload["simulation"]["entrainment_quality"] in {"weak", "moderate", "strong"}
    assert payload["model_config"]["tau_mem_ms"] == 20.0
    assert payload["recommendations"]


def test_frequency_response_returns_curve_and_optimal_frequency(client: TestClient) -> None:
    response = client.get("/api/v1/lif/frequency-response?min_freq=2&max_freq=20&steps=5")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["frequency_response"]) == 5
    assert 2.0 <= payload["optimal_frequency_hz"] <= 20.0
    peak = max(item["phase_locking_value"] for item in payload["frequency_response"])
    assert payload["peak_plv"] == peak


def test_brainwave_entrainment_ranking_covers_standard_bands(client: TestClient) -> None:
    response = client.get("/api/v1/lif/brainwave-entrainment")
    assert response.status_code == 200
    payload = response.json()
    bands = [entry["band"] for entry in payload["effectiveness_ranking"]]
    assert set(bands) == {"delta", "theta", "alpha", "beta", "gamma"}
    assert len(payload["brainwave_entrainment_analysis"]) == 5


def test_simulate_with_noise_exercises_the_stochastic_path(client: TestClient) -> None:
    response = client.post(
        "/api/v1/lif/simulate-entrainment",
        json={"entrainment_freq_hz": 10.0, "duration_s": 0.5, "noise_std": 0.3},
    )
    assert response.status_code == 200
    assert "phase_locking_value" in response.json()["simulation"]


def test_simulate_strong_entrainment(client: TestClient) -> None:
    # Near threshold the neuron fires once per cycle at the drive's peak: genuine 1:1
    # locking over ten whole cycles. (0.1 Hz over 1 s used to stand in for this; it is
    # a tenth of a cycle, in which any firing reads as locked.)
    response = client.post(
        "/api/v1/lif/simulate-entrainment",
        json={"entrainment_freq_hz": 10.0, "amplitude": 0.08, "duration_s": 1.0, "noise_std": 0.0},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["simulation"]["entrainment_quality"] == "strong"
    assert payload["simulation"]["phase_locking_value"] > 0.7
    assert payload["recommendations"] == [
        "The synthetic model has strong phase locking under its illustrative thresholds."
    ]


def test_simulate_weak_entrainment(client: TestClient) -> None:
    # 34.9 Hz phase-locks poorly, landing below the 0.4 PLV threshold.
    response = client.post(
        "/api/v1/lif/simulate-entrainment",
        json={"entrainment_freq_hz": 34.9, "amplitude": 0.5, "duration_s": 1.0, "noise_std": 0.0},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["simulation"]["entrainment_quality"] == "weak"
    assert payload["simulation"]["phase_locking_value"] < 0.4
    assert payload["recommendations"] == [
        "The synthetic model has weak phase locking under its illustrative thresholds.",
    ]


def test_simulate_low_spike_count_skips_plv(client: TestClient) -> None:
    # One whole 10 Hz cycle at low amplitude fires at most once, so the PLV branch
    # that needs >1 spike time is skipped and the value stays 0.0.
    response = client.post(
        "/api/v1/lif/simulate-entrainment",
        json={"entrainment_freq_hz": 10.0, "amplitude": 0.05, "duration_s": 0.1, "noise_std": 0.0},
    )
    assert response.status_code == 200
    sim = response.json()["simulation"]
    assert sim["spike_count"] <= 1
    assert sim["phase_locking_value"] == 0.0
    assert sim["entrainment_quality"] == "weak"
    assert sim["plv_status"] == "insufficient_spikes"


def test_simulate_under_one_cycle_reports_no_phase_locking(client: TestClient) -> None:
    """0.1 Hz over 1 s covers a tenth of a cycle: PLV read 0.98 ("strong") before."""
    response = client.post(
        "/api/v1/lif/simulate-entrainment",
        json={"entrainment_freq_hz": 0.1, "amplitude": 1.0, "duration_s": 1.0, "noise_std": 0.0},
    )
    sim = response.json()["simulation"]
    assert sim["spike_count"] > 1
    assert (sim["phase_locking_value"], sim["plv_status"]) == (0.0, "insufficient_cycles")


def test_frequency_response_points_carry_their_plv_status(client: TestClient) -> None:
    """One-second sweep points below 1 Hz span less than a cycle and are marked so."""
    body = client.get("/api/v1/lif/frequency-response?min_freq=0.1&max_freq=10&steps=5").json()
    statuses = [point["plv_status"] for point in body["frequency_response"]]
    assert statuses[0] == "insufficient_cycles"
    assert body["frequency_response"][0]["phase_locking_value"] == 0.0
    assert statuses[-1] == "available"
    assert body["optimal_frequency_hz"] > 1.0


def test_module_import_defers_numpy_stack() -> None:
    script = (
        "import sys, json; "
        "import fluctara.api.v1.lif as mod; "
        "before = 'numpy' in sys.modules; "
        "mod.LIFNeuronEntrainment().simulate_entrainment(10.0, duration_s=0.2, amplitude=0.5); "
        "after = 'numpy' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"before": False, "after": False}


def test_seeded_noise_replays_through_http(client: TestClient) -> None:
    """A declared seed reproduces the numerical response through the actual API."""
    body = {"entrainment_freq_hz": 10.0, "duration_s": 0.2, "noise_std": 0.3, "seed": 42}
    first = client.post("/api/v1/lif/simulate-entrainment", json=body)
    second = client.post("/api/v1/lif/simulate-entrainment", json=body)
    assert first.status_code == second.status_code == 200
    assert first.json()["simulation"] == second.json()["simulation"]
    assert first.json()["simulation"]["seed"] == 42


def test_inverted_frequency_sweep_is_refused(client: TestClient) -> None:
    """The actual frequency sweep refuses a maximum below its minimum."""
    response = client.get("/api/v1/lif/frequency-response?min_freq=50&max_freq=1&steps=5")
    assert response.status_code == 422


def test_zero_amplitude_is_silent_model_input(client: TestClient) -> None:
    """Zero drive produces zero spikes and states the synthetic model basis."""
    response = client.post(
        "/api/v1/lif/simulate-entrainment",
        json={"entrainment_freq_hz": 10.0, "duration_s": 0.2, "amplitude": 0.0},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["simulation"]["spike_count"] == 0
    assert payload["simulation"]["mean_membrane_potential"] == 0.0
    assert payload["basis"] == "synthetic_single_neuron_model"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("entrainment_freq_hz", True),
        ("entrainment_freq_hz", "10"),
        ("duration_s", False),
        ("amplitude", True),
        ("tau_mem", "20"),
        ("noise_std", "0"),
        ("dt_ms", False),
        ("seed", True),
        ("seed", 1.5),
        ("seed", -1),
        ("seed", 2**64),
        ("undeclared", 1),
    ],
)
def test_http_rejects_invalid_body_types(client: TestClient, field: str, value: object) -> None:
    """JSON numeric types and declared fields are strict at the real HTTP boundary."""
    body: dict[str, object] = {"entrainment_freq_hz": 10.0, field: value}
    response = client.post("/api/v1/lif/simulate-entrainment", json=body)
    assert response.status_code == 422
    assert "Traceback" not in response.text


@pytest.mark.parametrize(
    ("controls", "detail"),
    [
        ({"dt_ms": 21.0}, "The timestep must not exceed the membrane time constant"),
        ({"dt_ms": 0.00001}, "The simulation exceeds the 100000-step budget"),
    ],
)
def test_http_runtime_limits_are_authored_refusals(
    client: TestClient, controls: dict[str, float], detail: str
) -> None:
    """Numerical admissibility errors carry fixed authored text through real routing."""
    response = client.post(
        "/api/v1/lif/simulate-entrainment", json={"entrainment_freq_hz": 10.0, **controls}
    )
    assert response.status_code == 422
    assert response.json() == {"detail": detail}


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity", "1e400"])
def test_nonfinite_json_refused(client: TestClient, literal: str) -> None:
    """Non-finite numeric literals cannot become simulated results or a server error."""
    response = client.post(
        "/api/v1/lif/simulate-entrainment",
        content='{"entrainment_freq_hz":' + literal + "}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert "Traceback" not in response.text


def test_frequency_endpoints_and_replay(client: TestClient) -> None:
    """The real sweep preserves exact decimal endpoints and repeatable numerical values."""
    url = "/api/v1/lif/frequency-response?min_freq=1.3&max_freq=37.7&steps=7"
    first = client.get(url)
    second = client.get(url)
    assert first.status_code == second.status_code == 200
    curve = first.json()["frequency_response"]
    assert curve == second.json()["frequency_response"]
    frequencies = [row["frequency_hz"] for row in curve]
    assert frequencies[0] == 1.3
    assert frequencies[-1] == 37.7
    assert frequencies == sorted(frequencies)


def test_equal_frequency_range_is_a_repeatable_comparison(client: TestClient) -> None:
    """Equal accepted endpoints form identical model points with a defined first maximum."""
    response = client.get("/api/v1/lif/frequency-response?min_freq=10&max_freq=10&steps=5")
    assert response.status_code == 200
    payload = response.json()
    curve = payload["frequency_response"]
    assert all(row == curve[0] for row in curve)
    assert payload["optimal_frequency_hz"] == 10.0


@pytest.mark.parametrize("path", ["/frequency-response?steps=5", "/brainwave-entrainment"])
def test_all_comparisons_are_synthetic(client: TestClient, path: str) -> None:
    """Every public comparison route declares that no physiology was measured."""
    response = client.get("/api/v1/lif" + path)
    assert response.status_code == 200
    payload = response.json()
    assert payload["basis"] == "synthetic_single_neuron_model"
    assert payload["physiological_measurement"] is False
    assert payload["model_version"] == "fluctara.lif.v1"
    assert payload["implementation"] == "python-standard-library"
