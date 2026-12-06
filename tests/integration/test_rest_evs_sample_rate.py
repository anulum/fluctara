# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — REST EVS Per-Stream Sample Rate Integration Tests
"""Verify REST EVS routes honour sample_rate, lock until reset, and refuse mismatches with 409."""

from __future__ import annotations

import json
import math
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.evs import accounts
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_SAMPLE_ROUTES = (
    ("/api/v1/evs/baseline/sample", {"voltages": [1.0, 2.0]}),
    ("/api/v1/evs/samples", {"voltages": [1.0, 2.0]}),
    ("/api/v1/evs/sample", {"voltage": 1.0}),
)


def _sine(hz: float, rate: float, seconds: float, amplitude: float = 20.0) -> list[float]:
    n = int(round(rate * seconds))
    return [amplitude * math.sin(2.0 * math.pi * hz * i / rate) for i in range(n)]


@pytest.fixture(scope="module")
def app_client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    """Reuse one real app client with an isolated SQLite rights store and no mocks."""
    db_dir: Path = tmp_path_factory.mktemp("rest_evs_rate_rights")
    previous = os.environ.get("FLUCTARA_RIGHTS_DB_PATH")
    os.environ["FLUCTARA_RIGHTS_DB_PATH"] = str(db_dir / "rights.db")
    reset_rights_store()
    try:
        yield TestClient(create_app(), raise_server_exceptions=False)
    finally:
        reset_rights_store()
        if previous is None:
            os.environ.pop("FLUCTARA_RIGHTS_DB_PATH", None)
        else:
            os.environ["FLUCTARA_RIGHTS_DB_PATH"] = previous


def _headers_for(app_client: TestClient, user_id: str, *, grant_biometric: bool) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}
    if grant_biometric:
        consent = app_client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
            headers=headers,
        )
        assert consent.status_code == 200, consent.text
    return headers


@pytest.mark.parametrize(
    ("rate", "signal_hz", "expected_band"),
    [
        (200.0, 7.0, "theta"),
        (250.0, 7.0, "theta"),
        (256.0, 7.0, "theta"),
        (500.0, 10.0, "alpha"),
        (1000.0, 10.0, "alpha"),
    ],
)
def test_rest_evs_baseline_and_live_scoring_honour_sample_rate(
    app_client: TestClient,
    rate: float,
    signal_hz: float,
    expected_band: str,
) -> None:
    """Baseline band powers and live EVS scoring match the declared rate across 200–1 000 Hz."""
    uid = f"evs-rate-{int(rate)}"
    headers = _headers_for(app_client, uid, grant_biometric=True)

    assert app_client.post("/api/v1/evs/baseline/start", headers=headers).status_code == 200
    r_base = app_client.post(
        "/api/v1/evs/baseline/sample",
        json={"voltages": _sine(signal_hz, rate, 2.0, amplitude=10.0), "sample_rate": rate},
        headers=headers,
    )
    assert r_base.status_code == 200, r_base.text

    r_fin = app_client.post("/api/v1/evs/baseline/finalize", headers=headers)
    assert r_fin.status_code == 200, r_fin.text
    baseline = r_fin.json()["baseline"]
    assert baseline is not None
    dominant = max(("delta", "theta", "alpha", "beta", "gamma"), key=lambda b: baseline[b])
    assert dominant == expected_band, (
        f"{signal_hz} Hz @ {rate} Hz misread as {dominant}: {baseline}"
    )

    assert (
        app_client.post(
            "/api/v1/evs/session/start", json={"hz": signal_hz}, headers=headers
        ).status_code
        == 200
    )
    r_live = app_client.post(
        "/api/v1/evs/samples",
        json={"voltages": _sine(signal_hz, rate, 10.0, amplitude=30.0), "sample_rate": rate},
        headers=headers,
    )
    assert r_live.status_code == 200, r_live.text
    snap = r_live.json()["snapshot"]
    assert snap is not None
    assert snap["evs_score"] > 0.0
    assert accounts.get(uid).scorer.sample_rate == rate


def test_rest_evs_single_sample_route_locks_rate_and_refuses_mismatch(
    app_client: TestClient,
) -> None:
    """POST /api/v1/evs/sample locks the declared sample_rate and rejects changes with 409."""
    uid = "evs-single-sample-lock"
    headers = _headers_for(app_client, uid, grant_biometric=True)
    assert (
        app_client.post("/api/v1/evs/target", json={"hz": 10.0}, headers=headers).status_code == 200
    )

    first = app_client.post(
        "/api/v1/evs/sample",
        json={"voltage": 1.5, "sample_rate": 500.0},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    assert accounts.get(uid).scorer.sample_rate == 500.0

    same = app_client.post(
        "/api/v1/evs/sample",
        json={"voltage": 2.0, "sample_rate": 500.0},
        headers=headers,
    )
    assert same.status_code == 200, same.text

    mismatch = app_client.post(
        "/api/v1/evs/sample",
        json={"voltage": 3.0, "sample_rate": 200.0},
        headers=headers,
    )
    assert mismatch.status_code == 409
    assert "locked to 500 Hz" in str(mismatch.json()["detail"])

    omitted = app_client.post(
        "/api/v1/evs/sample",
        json={"voltage": 3.0},
        headers=headers,
    )
    assert omitted.status_code == 409
    assert "locked to 500 Hz" in str(omitted.json()["detail"])
    assert accounts.get(uid).scorer.samples_added == 2


def test_rest_evs_rate_mismatch_and_reset_unlock_flow(app_client: TestClient) -> None:
    """Mismatched rates fail with 409 without adding samples; POST /reset unlocks a new rate."""
    uid = "evs-reset-unlock"
    headers = _headers_for(app_client, uid, grant_biometric=True)

    assert app_client.post("/api/v1/evs/baseline/start", headers=headers).status_code == 200
    assert (
        app_client.post(
            "/api/v1/evs/baseline/sample",
            json={"voltages": _sine(7.0, 200.0, 2.0), "sample_rate": 200.0},
            headers=headers,
        ).status_code
        == 200
    )
    samples_before = accounts.get(uid).scorer.samples_added

    for path, body in (
        ("/api/v1/evs/baseline/sample", {"voltages": [1.0], "sample_rate": 500.0}),
        ("/api/v1/evs/samples", {"voltages": [1.0], "sample_rate": 500.0}),
        ("/api/v1/evs/samples", {"voltages": [1.0]}),
        ("/api/v1/evs/sample", {"voltage": 1.0, "sample_rate": 256.0}),
    ):
        resp = app_client.post(path, json=body, headers=headers)
        assert resp.status_code == 409, f"{path} {body} -> {resp.status_code} {resp.text}"
        assert "locked to 200 Hz" in str(resp.json()["detail"])

    assert accounts.get(uid).scorer.samples_added == samples_before

    # Reset unlocks the scorer so it can retune to 500 Hz and then back to default 256 Hz.
    assert app_client.post("/api/v1/evs/reset", headers=headers).status_code == 200
    assert app_client.post("/api/v1/evs/baseline/start", headers=headers).status_code == 200
    assert (
        app_client.post(
            "/api/v1/evs/baseline/sample",
            json={"voltages": _sine(10.0, 500.0, 2.0), "sample_rate": 500.0},
            headers=headers,
        ).status_code
        == 200
    )
    bp_500 = app_client.post("/api/v1/evs/baseline/finalize", headers=headers).json()["baseline"]
    assert bp_500 is not None and bp_500["alpha"] > bp_500["theta"]
    assert accounts.get(uid).scorer.sample_rate == 500.0

    # Reset again and verify omitted sample_rate retunes cleanly back to legacy 256 Hz.
    assert app_client.post("/api/v1/evs/reset", headers=headers).status_code == 200
    assert app_client.post("/api/v1/evs/baseline/start", headers=headers).status_code == 200
    assert (
        app_client.post(
            "/api/v1/evs/baseline/sample",
            json={"voltages": _sine(7.0, 256.0, 2.0)},
            headers=headers,
        ).status_code
        == 200
    )
    assert accounts.get(uid).scorer.sample_rate == 256.0


def test_rest_evs_prepopulated_scorer_refuses_retune_with_409(app_client: TestClient) -> None:
    """If an unlocked scorer already holds samples, retuning to a new rate fails closed (409)."""
    uid = "evs-prepopulated"
    headers = _headers_for(app_client, uid, grant_biometric=True)
    acct = accounts.get(uid)
    acct.scorer.add_sample(1.0)

    resp = app_client.post(
        "/api/v1/evs/samples",
        json={"voltages": [2.0], "sample_rate": 200.0},
        headers=headers,
    )
    assert resp.status_code == 409
    assert "cannot change its sample rate" in str(resp.json()["detail"])
    assert acct.scorer.sample_rate == 256.0
    assert acct.scorer.samples_added == 1


@pytest.mark.parametrize(("path", "base_body"), _SAMPLE_ROUTES)
@pytest.mark.parametrize(
    "bad_rate",
    [0.0, -1.0, 63.9, 4096.1, True, False, "256Hz"],
    ids=repr,
)
def test_rest_evs_rejects_unusable_sample_rate_with_422(
    app_client: TestClient,
    path: str,
    base_body: dict[str, Any],
    bad_rate: Any,
) -> None:
    """Out-of-range, boolean, and non-numeric sample rates return HTTP 422 before state lookup."""
    headers = _headers_for(app_client, "evs-bad-rate", grant_biometric=True)
    resp = app_client.post(path, json={**base_body, "sample_rate": bad_rate}, headers=headers)
    assert resp.status_code == 422


@pytest.mark.parametrize(("path", "base_body"), _SAMPLE_ROUTES)
@pytest.mark.parametrize("raw_rate", ["NaN", "Infinity", "-Infinity"])
def test_rest_evs_rejects_non_finite_sample_rate_with_422(
    app_client: TestClient,
    path: str,
    base_body: dict[str, Any],
    raw_rate: str,
) -> None:
    """Non-finite JSON sample_rate tokens return HTTP 422 via allow_inf_nan=False."""
    headers = _headers_for(app_client, "evs-nan-rate", grant_biometric=True)
    prefix = json.dumps(base_body)[:-1]
    body = f'{prefix}, "sample_rate": {raw_rate}}}'
    resp = app_client.post(
        path,
        content=body,
        headers={**headers, "Content-Type": "application/json"},
    )
    assert resp.status_code == 422


def test_rest_evs_consent_runs_before_rate_lock(app_client: TestClient) -> None:
    """Without PUR-BIOMETRIC consent, non-256 Hz requests return 403 and create no scorer."""
    uid = "evs-no-consent-rate"
    headers = _headers_for(app_client, uid, grant_biometric=False)
    for path, body in _SAMPLE_ROUTES:
        resp = app_client.post(path, json={**body, "sample_rate": 200.0}, headers=headers)
        assert resp.status_code == 403, resp.text
        detail = resp.json()["detail"]
        assert (detail["code"], detail["purpose"]) == ("privacy_choice_required", "PUR-BIOMETRIC")
    assert accounts.pop(uid) is None
