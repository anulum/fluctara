# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — REST EEG Sample Rate Integration Tests
"""Verify REST EEG spectral routes and BiometricsAnalyzer.eeg_peak_frequency honour sample_rate."""

from __future__ import annotations

import json
import math
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.biometrics.processing import BiometricsAnalyzer, band_power_window
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

THETA_HZ = 7.0
ALPHA_HZ = 9.5
RATES_HZ = [64, 125, 200, 250, 256, 500, 1000, 1024, 2048, 4096]


def _sine(hz: float, rate: float, n: int) -> list[float]:
    return [20.0 * math.sin(2.0 * math.pi * hz * i / rate) for i in range(n)]


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    """Return an authenticated test client with real PUR-BIOMETRIC consent."""
    db_dir: Path = tmp_path_factory.mktemp("eeg_sample_rate_rights")
    previous = os.environ.get("FLUCTARA_RIGHTS_DB_PATH")
    os.environ["FLUCTARA_RIGHTS_DB_PATH"] = str(db_dir / "rights.db")
    reset_rights_store()
    try:
        c = TestClient(create_app(), raise_server_exceptions=False)
        token = create_token("eeg-rate-tester", _AUTH_SECRET)
        c.headers["Authorization"] = f"Bearer {token}"
        consent = c.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
        )
        assert consent.status_code == 200, consent.text
        yield c
    finally:
        reset_rights_store()
        if previous is None:
            os.environ.pop("FLUCTARA_RIGHTS_DB_PATH", None)
        else:
            os.environ["FLUCTARA_RIGHTS_DB_PATH"] = previous


@pytest.mark.parametrize("rate", RATES_HZ)
def test_rest_band_powers_and_peak_frequency_honour_sample_rate(
    client: TestClient, rate: int
) -> None:
    """7 Hz reads as Theta (~7 Hz peak) and 9.5 Hz as Alpha (~9.5 Hz peak) at every rate."""
    window = band_power_window(float(rate))
    theta_sig = _sine(THETA_HZ, float(rate), window)
    alpha_sig = _sine(ALPHA_HZ, float(rate), window)

    r_bp_theta = client.post(
        "/api/v1/biometrics/eeg/band_powers",
        json={"signal": theta_sig, "sample_rate": float(rate)},
    )
    assert r_bp_theta.status_code == 200
    assert r_bp_theta.json()["dominant"] == "Theta"

    r_bp_alpha = client.post(
        "/api/v1/biometrics/eeg/band_powers",
        json={"signal": alpha_sig, "sample_rate": float(rate)},
    )
    assert r_bp_alpha.status_code == 200
    assert r_bp_alpha.json()["dominant"] == "Alpha"

    r_pk_theta = client.post(
        "/api/v1/biometrics/eeg/peak_frequency",
        json={"signal": theta_sig, "sample_rate": float(rate)},
    )
    assert r_pk_theta.status_code == 200
    assert r_pk_theta.json()["peak_hz"] == pytest.approx(THETA_HZ, abs=1.0)

    r_pk_alpha = client.post(
        "/api/v1/biometrics/eeg/peak_frequency",
        json={"signal": alpha_sig, "sample_rate": float(rate)},
    )
    assert r_pk_alpha.status_code == 200
    assert r_pk_alpha.json()["peak_hz"] == pytest.approx(ALPHA_HZ, abs=1.0)


def test_rest_omitted_and_null_sample_rate_match_256_hz(client: TestClient) -> None:
    """Omitting sample_rate or passing null preserves the default 256 Hz calculation."""
    sig = _sine(ALPHA_HZ, 256.0, 256)
    for path in ("/api/v1/biometrics/eeg/band_powers", "/api/v1/biometrics/eeg/peak_frequency"):
        omitted = client.post(path, json={"signal": sig})
        explicit_null = client.post(path, json={"signal": sig, "sample_rate": None})
        explicit_256 = client.post(path, json={"signal": sig, "sample_rate": 256.0})
        assert omitted.status_code == 200
        assert explicit_null.status_code == 200
        assert explicit_256.status_code == 200
        assert omitted.json() == explicit_null.json() == explicit_256.json()


@pytest.mark.parametrize(
    "bad_rate",
    [0.0, -1.0, 63.9, 4096.1, True, False, "256Hz"],
    ids=repr,
)
@pytest.mark.parametrize(
    "path",
    ["/api/v1/biometrics/eeg/band_powers", "/api/v1/biometrics/eeg/peak_frequency"],
)
def test_rest_rejects_unusable_sample_rate_with_422(
    client: TestClient, path: str, bad_rate: Any
) -> None:
    """Out-of-range, boolean, and non-numeric sample rates return HTTP 422."""
    sig = _sine(ALPHA_HZ, 256.0, 256)
    resp = client.post(path, json={"signal": sig, "sample_rate": bad_rate})
    assert resp.status_code == 422


@pytest.mark.parametrize("raw_rate", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize(
    "path",
    ["/api/v1/biometrics/eeg/band_powers", "/api/v1/biometrics/eeg/peak_frequency"],
)
def test_rest_rejects_non_finite_sample_rate_with_422(
    client: TestClient, path: str, raw_rate: str
) -> None:
    """Non-finite JSON sample_rate tokens return HTTP 422 via allow_inf_nan=False."""
    sig = json.dumps(_sine(ALPHA_HZ, 256.0, 256))
    body = f'{{"signal": {sig}, "sample_rate": {raw_rate}}}'
    resp = client.post(path, content=body, headers={"Content-Type": "application/json"})
    assert resp.status_code == 422


@pytest.mark.parametrize(
    ("rate", "short_len"),
    [
        (None, 64),
        (None, 100),
        (None, 255),
        (256.0, 255),
        (500.0, 256),
        (500.0, 511),
        (1000.0, 1023),
    ],
)
@pytest.mark.parametrize(
    "path",
    ["/api/v1/biometrics/eeg/band_powers", "/api/v1/biometrics/eeg/peak_frequency"],
)
def test_rest_short_signal_for_rate_returns_422_not_panic(
    client: TestClient, path: str, rate: float | None, short_len: int
) -> None:
    """Segments shorter than the selected rate's window fail closed with HTTP 422."""
    payload: dict[str, Any] = {"signal": _sine(ALPHA_HZ, rate or 256.0, short_len)}
    if rate is not None:
        payload["sample_rate"] = rate
    resp = client.post(path, json=payload)
    assert resp.status_code == 422
    assert "shorter than the required" in str(resp.json()["detail"])


def test_analyzer_eeg_peak_frequency_direct_sample_rate_support() -> None:
    """BiometricsAnalyzer.eeg_peak_frequency honours override rates, numpy ints, and validation."""
    analyzer = BiometricsAnalyzer()
    assert analyzer.eeg_peak_frequency(_sine(THETA_HZ, 200.0, 256), sample_rate=200.0) == (
        pytest.approx(THETA_HZ, abs=1.0)
    )
    assert analyzer.eeg_peak_frequency(_sine(ALPHA_HZ, 500.0, 512), sample_rate=np.int64(500)) == (
        pytest.approx(ALPHA_HZ, abs=1.0)
    )
    assert analyzer.eeg_peak_frequency(_sine(ALPHA_HZ, 256.0, 256)) == (
        analyzer.eeg_peak_frequency(_sine(ALPHA_HZ, 256.0, 256), sample_rate=None)
    )
    with pytest.raises(ValueError, match="EEG sample rate"):
        analyzer.eeg_peak_frequency(_sine(ALPHA_HZ, 256.0, 256), sample_rate=0.0)
