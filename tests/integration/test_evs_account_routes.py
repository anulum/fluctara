# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS routes keep one scorer per account
"""Exercise account isolation and scoring through the authenticated EVS routes."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from time import monotonic
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.evs as evs_module
from fluctara.api.v1.evs import MAX_HISTORY, MAX_VOLTAGES_PER_REQUEST
from fluctara.evs.scorer import _HAS_RUST, MAX_BASELINE_SECONDS, EVSScorer
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

# At 256 Hz the five-second FFT rounds up to 2048 samples, with 500 ms hops.
_WINDOW = 2048
_HOP = 128
_ALICE = "evs-account-alice"
_BOB = "evs-account-bob"


@pytest.fixture
def app_client(app: FastAPI) -> Iterator[TestClient]:
    """Keep the production account registry and remove only these tests' accounts."""
    users = (_ALICE, _BOB)
    for user in users:
        evs_module.accounts.discard(user)
    try:
        yield TestClient(app)
    finally:
        for user in users:
            evs_module.accounts.discard(user)


def _headers(user: str) -> dict[str, str]:
    """Return bearer headers for the test account."""
    return {"Authorization": f"Bearer {create_token(user, _AUTH_SECRET)}"}


def _alpha(n: int, amplitude: float = 30.0) -> list[float]:
    """Sample a 10 Hz rhythm at the default rate."""
    return [amplitude * math.sin(math.tau * 10 * i / 256) for i in range(n)]


def test_accounts_do_not_share_scorer_or_session(
    app_client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A second account cannot inherit readings, a baseline, a target or a session."""
    alice, bob = _headers(_ALICE), _headers(_BOB)
    grant_biometrics(_ALICE)
    refused = app_client.post("/api/v1/evs/samples", headers=bob, json={"voltages": [1.0]})
    assert refused.status_code == 403
    assert refused.json()["detail"]["reason"] == "missing_grant"
    started = app_client.post("/api/v1/evs/session/start", headers=alice, json={"hz": 10.0})
    if not _HAS_RUST:
        assert started.status_code == 503
        assert app_client.get("/api/v1/evs/history", headers=bob).status_code == 503
        return
    assert started.is_success
    assert app_client.post("/api/v1/evs/baseline/start", headers=alice).is_success
    added = app_client.post(
        "/api/v1/evs/baseline/sample", headers=alice, json={"voltages": _alpha(_WINDOW, 5.0)}
    )
    assert added.json() == {"samples_added": _WINDOW}
    baseline = app_client.post("/api/v1/evs/baseline/finalize", headers=alice).json()["baseline"]
    assert baseline["alpha"] > 0
    scored = app_client.post(
        "/api/v1/evs/samples", headers=alice, json={"voltages": _alpha(_WINDOW + 2 * _HOP)}
    )
    last = scored.json()["snapshot"]
    assert last["baseline_band_power"] == pytest.approx(baseline["alpha"])
    assert last["target_hz"] == 10.0
    assert last["evs_score"] > 0

    assert app_client.get("/api/v1/evs/snapshot", headers=bob).json() == {"snapshot": None}
    assert app_client.get("/api/v1/evs/history", headers=bob).json() == {"history": [], "count": 0}
    bob_summary = app_client.post("/api/v1/evs/session/stop", headers=bob).json()["summary"]
    assert bob_summary["total_duration_s"] == 0.0
    assert bob_summary["total_snapshots"] == 0
    first = evs_module.accounts.get(_ALICE)
    second = evs_module.accounts.get(_BOB)
    assert first.scorer is not second.scorer
    assert first.scorer.target_hz == 10.0
    assert second.scorer.target_hz is None
    assert first.scorer.has_baseline and not second.scorer.has_baseline
    assert first.session_start is not None and second.session_start is None
    history = app_client.get("/api/v1/evs/history?n=2", headers=alice).json()
    assert history["count"] == 3
    assert history["history"] == first.scorer.history(3)[-2:]
    assert history["history"][-1] == last


def test_target_and_baseline_routes(
    app_client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Finalize and stop report the same measured baseline and window decisions."""
    h = _headers(_ALICE)
    target = app_client.post("/api/v1/evs/target", headers=h, json={"hz": 12.5})
    if not _HAS_RUST:
        assert target.status_code == 503
        assert app_client.post("/api/v1/evs/baseline/start", headers=h).status_code == 503
        return
    assert target.json() == {"target_hz": 12.5}
    reason = "Collect at least one second of baseline samples"
    empty = {
        "evaluated_windows": 0,
        "accepted_windows": 0,
        "rejected_windows": 0,
        "accepted": False,
        "refusal_reason": reason,
    }
    assert app_client.post("/api/v1/evs/baseline/stop", headers=h).json() == {
        "status": "error",
        "error": reason,
        "baseline_report": empty,
    }
    assert app_client.post("/api/v1/evs/baseline/finalize", headers=h).json() == {
        "baseline": None,
        "baseline_report": empty,
    }
    grant_biometrics(_ALICE)
    assert app_client.post("/api/v1/evs/baseline/start", headers=h).json() == {
        "status": "collecting"
    }
    added = app_client.post(
        "/api/v1/evs/baseline/sample", headers=h, json={"voltages": _alpha(_WINDOW)}
    )
    assert added.json() == {"samples_added": _WINDOW}
    report = {
        "evaluated_windows": 1,
        "accepted_windows": 1,
        "rejected_windows": 0,
        "accepted": True,
        "refusal_reason": None,
    }
    finalized = app_client.post("/api/v1/evs/baseline/finalize", headers=h).json()
    powers = finalized["baseline"]
    assert powers["alpha"] > 0
    assert powers["alpha"] == pytest.approx(powers["total"], rel=0.01)
    assert finalized["baseline_report"] == report
    assert app_client.post("/api/v1/evs/baseline/stop", headers=h).json() == {
        "status": "ok",
        "baseline_powers": powers,
        "baseline_report": report,
    }
    assert evs_module.accounts.get(_ALICE).scorer.target_hz == 12.5


def test_session_clock_runs_from_start_to_stop(app_client: TestClient) -> None:
    """Bracket both duration measurements with the real monotonic clock."""
    h = _headers(_ALICE)
    before = monotonic()
    started = app_client.post("/api/v1/evs/session/start", headers=h, json={"hz": 8.0})
    after = monotonic()
    if not _HAS_RUST:
        assert started.status_code == 503
        assert app_client.get("/api/v1/evs/session/summary", headers=h).status_code == 503
        return
    assert started.json() == {"target_hz": 8.0, "status": "running"}
    start = evs_module.accounts.get(_ALICE).session_start
    assert start is not None and before <= start <= after
    summary = app_client.get("/api/v1/evs/session/summary", headers=h).json()
    assert after - start <= summary["total_duration_s"] <= monotonic() - start
    assert summary["total_snapshots"] == 0
    stopping = monotonic()
    stopped = app_client.post("/api/v1/evs/session/stop", headers=h).json()["summary"]
    assert stopping - start <= stopped["total_duration_s"] <= monotonic() - start
    assert stopped["total_snapshots"] == 0
    assert (
        app_client.get("/api/v1/evs/session/summary", headers=h).json()["total_duration_s"] == 0.0
    )


def test_sample_routes_and_reset(
    app_client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A batch reports its last completed window, even with trailing partial data."""
    h = _headers(_ALICE)
    grant_biometrics(_ALICE)
    started = app_client.post("/api/v1/evs/session/start", headers=h, json={"hz": 10.0})
    if not _HAS_RUST:
        assert started.status_code == 503
        assert (
            app_client.post("/api/v1/evs/sample", headers=h, json={"voltage": 0.5}).status_code
            == 503
        )
        return
    assert started.is_success
    signal = _alpha(_WINDOW + 2 * _HOP + 1)
    partial = app_client.post(
        "/api/v1/evs/samples", headers=h, json={"voltages": signal[: _WINDOW - 1]}
    )
    assert partial.json() == {"snapshot": None, "samples_processed": _WINDOW - 1}
    single = app_client.post("/api/v1/evs/sample", headers=h, json={"voltage": signal[_WINDOW - 1]})
    first = single.json()["snapshot"]
    assert first["target_band"] == "alpha"
    assert first["spectral_peak_hz"] == pytest.approx(10.0)
    batch = app_client.post(
        "/api/v1/evs/samples", headers=h, json={"voltages": signal[_WINDOW:]}
    ).json()
    assert batch["samples_processed"] == 2 * _HOP + 1
    silent = app_client.post("/api/v1/evs/samples", headers=h, json={"voltages": [4.0]})
    assert silent.json() == {"snapshot": None, "samples_processed": 1}
    history = app_client.get("/api/v1/evs/history", headers=h).json()
    assert history["count"] == 3
    assert history["history"][0] == first
    assert history["history"][-1] == batch["snapshot"]
    assert history["history"][-2] != batch["snapshot"]
    assert app_client.get("/api/v1/evs/samples?n=2", headers=h).json() == {
        "samples": history["history"][-2:]
    }
    assert app_client.get("/api/v1/evs/snapshot", headers=h).json() == {
        "snapshot": batch["snapshot"]
    }
    account = evs_module.accounts.get(_ALICE)
    assert account.scorer.samples_added == len(signal) + 1
    assert app_client.post("/api/v1/evs/reset", headers=h).json() == {"status": "reset"}
    assert account.scorer.samples_added == 0
    assert account.scorer.target_hz is None
    assert account.sample_rate_locked is None
    assert app_client.get("/api/v1/evs/history", headers=h).json() == {"history": [], "count": 0}
    assert (
        app_client.get("/api/v1/evs/session/summary", headers=h).json()["total_duration_s"] == 0.0
    )


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/api/v1/evs/samples", {"voltages": [0.0] * (MAX_VOLTAGES_PER_REQUEST + 1)}),
        (
            "post",
            "/api/v1/evs/baseline/sample",
            {"voltages": [0.0] * (MAX_VOLTAGES_PER_REQUEST + 1)},
        ),
        ("get", "/api/v1/evs/history?n=0", None),
        ("get", f"/api/v1/evs/history?n={MAX_HISTORY + 1}", None),
        ("get", f"/api/v1/evs/samples?n={MAX_HISTORY + 1}", None),
        ("post", "/api/v1/evs/target", {"hz": 1000.0}),
    ],
)
def test_oversized_or_out_of_range_requests_are_refused(
    app_client: TestClient,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    """Voltage batches, history sizes and targets are bounded before any scorer is built."""
    response = app_client.request(method, path, headers=_headers(_ALICE), json=body)
    assert response.status_code == 422
    assert evs_module.accounts.pop(_ALICE) is None


def test_every_route_answers_503_without_the_engine(
    app_client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Exercise the same requests in both the native and Python-only builds."""
    grant_biometrics(_ALICE)
    h = _headers(_ALICE)
    for method, path, body in [
        ("post", "/api/v1/evs/target", {"hz": 10.0}),
        ("post", "/api/v1/evs/baseline/start", None),
        ("post", "/api/v1/evs/baseline/sample", {"voltages": [0.1]}),
        ("post", "/api/v1/evs/baseline/finalize", None),
        ("post", "/api/v1/evs/baseline/stop", None),
        ("post", "/api/v1/evs/session/start", {"hz": 10.0}),
        ("post", "/api/v1/evs/session/stop", None),
        ("get", "/api/v1/evs/session/summary", None),
        ("post", "/api/v1/evs/sample", {"voltage": 0.1}),
        ("post", "/api/v1/evs/samples", {"voltages": [0.1]}),
        ("get", "/api/v1/evs/samples", None),
        ("get", "/api/v1/evs/snapshot", None),
        ("get", "/api/v1/evs/history", None),
        ("post", "/api/v1/evs/reset", None),
    ]:
        response = app_client.request(method, path, headers=h, json=body)
        if _HAS_RUST:
            assert response.status_code == 200, path
        else:
            assert response.status_code == 503, path
            assert response.json()["detail"] == "Rust engine not available"
    if not _HAS_RUST:
        assert evs_module.accounts.pop(_ALICE) is None


def test_routes_require_a_signed_in_account(app_client: TestClient) -> None:
    """Without a bearer token no scorer is reached."""
    assert app_client.get("/api/v1/evs/snapshot").status_code == 401


def test_default_factory_builds_a_real_scorer_or_reports_the_missing_engine() -> None:
    """The production factory builds an :class:`EVSScorer`, or raises without the engine."""
    if _HAS_RUST:
        assert isinstance(evs_module._new_account().scorer, EVSScorer)
    else:
        with pytest.raises(RuntimeError, match="compiled Rust extension"):
            evs_module._new_account()


def test_a_baseline_over_ten_minutes_is_refused_whole(
    app_client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """The batch that would make it too long is a conflict and adds nothing."""
    pytest.importorskip("fluctara_engine")
    alice = _headers(_ALICE)
    grant_biometrics(_ALICE)
    assert app_client.post("/api/v1/evs/baseline/start", headers=alice).is_success
    longest = MAX_BASELINE_SECONDS * 64
    replies = [
        app_client.post(
            "/api/v1/evs/baseline/sample",
            headers=alice,
            json={"voltages": [0.5] * count, "sample_rate": 64.0},
        )
        for count in (longest, 1)
    ]
    assert replies[0].json() == {"samples_added": longest}
    assert (replies[1].status_code, replies[1].json()["detail"]) == (
        409,
        "A baseline holds at most 600 s; finalise it or start it again",
    )
    assert evs_module.accounts.get(_ALICE).scorer.samples_added == longest
