# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — REST Short EEG Signal Refusal Integration Tests
"""Verify REST EEG spectral routes refuse short signals with HTTP 422 rather than HTTP 500."""

from __future__ import annotations

import math
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_SPECTRAL_PATHS = (
    "/api/v1/biometrics/eeg/band_powers",
    "/api/v1/biometrics/eeg/peak_frequency",
)


def _alpha_sine(n: int, rate: float = 256.0) -> list[float]:
    return [20.0 * math.sin(2.0 * math.pi * 10.0 * i / rate) for i in range(n)]


@pytest.fixture(scope="module")
def app_client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    """Isolate the real SQLite rights store and reuse one real app client across cases."""
    db_dir: Path = tmp_path_factory.mktemp("eeg_short_input_rights")
    previous = os.environ.get("FLUCTARA_RIGHTS_DB_PATH")
    os.environ["FLUCTARA_RIGHTS_DB_PATH"] = str(db_dir / "rights.db")
    reset_rights_store()
    try:
        client = TestClient(create_app(), raise_server_exceptions=False)
        yield client
    finally:
        reset_rights_store()
        if previous is None:
            os.environ.pop("FLUCTARA_RIGHTS_DB_PATH", None)
        else:
            os.environ["FLUCTARA_RIGHTS_DB_PATH"] = previous


def _headers_for(app_client: TestClient, user_id: str, *, grant_biometric: bool) -> dict[str, str]:
    """Return bearer headers for ``user_id`` with optional real PUR-BIOMETRIC consent."""
    headers = {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}
    if grant_biometric:
        consent = app_client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
            headers=headers,
        )
        assert consent.status_code == 200, consent.text
    return headers


@pytest.mark.parametrize("path", _SPECTRAL_PATHS)
@pytest.mark.parametrize("length", [64, 100, 255])
def test_spectral_routes_return_422_for_short_signal_within_schema_bounds(
    app_client: TestClient, path: str, length: int
) -> None:
    """Signals of 64–255 samples pass schema validation and map ValueError to HTTP 422."""
    headers = _headers_for(app_client, f"short-eeg-{length}", grant_biometric=True)
    resp = app_client.post(path, json={"signal": _alpha_sine(length)}, headers=headers)
    assert resp.status_code == 422, resp.text
    detail = str(resp.json()["detail"])
    assert f"({length})" in detail
    assert "256-sample window at 256 Hz" in detail


def test_spectral_routes_return_200_at_full_256_sample_window(app_client: TestClient) -> None:
    """A 256-sample 10 Hz alpha sinusoid succeeds with HTTP 200 on both spectral routes."""
    headers = _headers_for(app_client, "full-eeg-256", grant_biometric=True)
    signal = _alpha_sine(256)

    bp = app_client.post(
        "/api/v1/biometrics/eeg/band_powers", json={"signal": signal}, headers=headers
    )
    assert bp.status_code == 200, bp.text
    assert bp.json()["dominant"] == "Alpha"

    pk = app_client.post(
        "/api/v1/biometrics/eeg/peak_frequency", json={"signal": signal}, headers=headers
    )
    assert pk.status_code == 200, pk.text
    assert pk.json()["peak_hz"] == pytest.approx(10.0, abs=1.0)


@pytest.mark.parametrize("path", _SPECTRAL_PATHS)
def test_spectral_routes_keep_schema_minimum_and_consent_precedence(
    app_client: TestClient, path: str
) -> None:
    """Sub-64 signals fail schema validation (422) and unconsented 64-sample calls fail 403."""
    consented = _headers_for(app_client, "schema-min-63", grant_biometric=True)
    too_short = app_client.post(path, json={"signal": _alpha_sine(63)}, headers=consented)
    assert too_short.status_code == 422

    unconsented = _headers_for(app_client, "no-consent-64", grant_biometric=False)
    refused = app_client.post(path, json={"signal": _alpha_sine(64)}, headers=unconsented)
    assert refused.status_code == 403, refused.text
    detail = refused.json()["detail"]
    assert (detail["code"], detail["purpose"]) == ("privacy_choice_required", "PUR-BIOMETRIC")


def test_artifact_check_still_accepts_64_sample_signal(app_client: TestClient) -> None:
    """Keeping EEGSignalRequest.min_length=64 preserves /eeg/artifact_check for 64 samples."""
    headers = _headers_for(app_client, "artifact-64", grant_biometric=True)
    resp = app_client.post(
        "/api/v1/biometrics/eeg/artifact_check",
        json={"signal": _alpha_sine(64)},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["has_artifact"] is False
