# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS routes keep one scorer per account
"""Every /api/v1/evs route, driven through a recording scorer per account.

The routes used to share one module-global scorer and session clock, so one account's samples
changed every other account's baseline, snapshots and summary. The real-engine flow is covered
in ``test_evs_routes.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.evs as evs_module
from fluctara.api.v1.evs import MAX_HISTORY, MAX_VOLTAGES_PER_REQUEST, EvsAccount
from fluctara.evs.scorer import EVSScorer
from fluctara.platform.account_state import AccountState
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


class _RecordingScorer:
    """Stand-in for :class:`EVSScorer` that records what each route asked of it."""

    def __init__(self) -> None:
        """Start with no target, baseline or snapshots."""
        self.target_hz: float | None = None
        self.baseline: list[float] = []
        self.samples: list[float] = []
        self.snapshot_every = 1
        self.summary_durations: list[float] = []
        self.resets = 0
        # The rate a real EVSScorer starts at; the sample routes read it before scoring.
        self.sample_rate = 256.0

    def set_target(self, hz: float) -> None:
        """Record the target."""
        self.target_hz = hz

    def start_baseline(self) -> None:
        """Clear the baseline."""
        self.baseline = []

    def add_baseline_sample(self, voltage: float) -> None:
        """Record a baseline voltage."""
        self.baseline.append(voltage)

    def finalize_baseline(self) -> dict[str, float] | None:
        """Return a fixed baseline, or ``None`` without samples."""
        return {"alpha": float(len(self.baseline))} if self.baseline else None

    def last_baseline_report(self) -> dict[str, Any] | None:
        """Return a synthetic baseline report matching the recording scorer state."""
        if not self.baseline:
            return None
        return {
            "evaluated_windows": 1,
            "accepted_windows": 1,
            "rejected_windows": 0,
            "accepted": True,
            "refusal_reason": None,
        }

    def add_sample(self, voltage: float) -> dict[str, float] | None:
        """Record a voltage and return a snapshot every ``snapshot_every`` samples."""
        self.samples.append(voltage)
        if len(self.samples) % self.snapshot_every:
            return None
        return {"evs_score": voltage, "index": float(len(self.samples))}

    def latest_snapshot(self) -> dict[str, float] | None:
        """Return the last voltage as a snapshot, or ``None`` before any sample."""
        return {"evs_score": self.samples[-1]} if self.samples else None

    def history(self, n: int) -> list[dict[str, float]]:
        """Return the last ``n`` voltages as snapshots."""
        return [{"evs_score": v} for v in self.samples[-n:]]

    @property
    def snapshot_count(self) -> int:
        """Return how many samples were scored."""
        return len(self.samples)

    def session_summary(self, duration_s: float) -> dict[str, Any]:
        """Record the duration and return it with the sample count."""
        self.summary_durations.append(duration_s)
        return {"duration_s": duration_s, "samples": len(self.samples)}

    def reset(self) -> None:
        """Clear the target, baseline and samples, and count the reset."""
        self.target_hz = None
        self.baseline = []
        self.samples = []
        self.resets += 1


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the scorer routes; the biometric choice has its own tests."""
    monkeypatch.setattr("fluctara.api.v1.evs.require_biometric_choice", lambda user_id: None)


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    """Return a client for the full application without credentials."""
    return TestClient(create_app())


def _headers(user: str) -> dict[str, str]:
    """Return bearer headers for ``user``."""
    return {"Authorization": f"Bearer {create_token(user, _AUTH_SECRET)}"}


@pytest.fixture
def scorers(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[_RecordingScorer]]:
    """Install a fresh registry whose factory builds recording scorers; yield them in order."""
    built: list[_RecordingScorer] = []

    def factory() -> EvsAccount:
        scorer = _RecordingScorer()
        built.append(scorer)
        return EvsAccount(cast(EVSScorer, scorer))

    monkeypatch.setattr(evs_module, "accounts", AccountState(factory))
    yield built


def test_accounts_do_not_share_scorer_or_session(
    app_client: TestClient, scorers: list[_RecordingScorer]
) -> None:
    """Samples, targets, baselines and session clocks stay with the account that sent them."""
    alice, bob = _headers("alice"), _headers("bob")
    assert app_client.post("/api/v1/evs/session/start", headers=alice, json={"hz": 10.0}).is_success
    app_client.post("/api/v1/evs/samples", headers=alice, json={"voltages": [1.0, 2.0, 3.0]})
    app_client.post("/api/v1/evs/baseline/sample", headers=alice, json={"voltages": [0.5]})

    bob_snapshot = app_client.get("/api/v1/evs/snapshot", headers=bob).json()
    bob_history = app_client.get("/api/v1/evs/history", headers=bob).json()
    bob_summary = app_client.post("/api/v1/evs/session/stop", headers=bob).json()["summary"]

    assert bob_snapshot == {"snapshot": None}
    assert bob_history == {"history": [], "count": 0}
    assert bob_summary == {"duration_s": 0.0, "samples": 0}
    assert len(scorers) == 2
    assert scorers[0].target_hz == 10.0
    assert scorers[1].target_hz is None
    alice_history = app_client.get("/api/v1/evs/history?n=2", headers=alice).json()
    assert alice_history == {"history": [{"evs_score": 2.0}, {"evs_score": 3.0}], "count": 3}


def test_target_and_baseline_routes(
    app_client: TestClient, scorers: list[_RecordingScorer]
) -> None:
    """Target, baseline start, samples, finalize and the stop alias act on the caller's scorer."""
    h = _headers("alice")
    assert app_client.post("/api/v1/evs/target", headers=h, json={"hz": 12.5}).json() == {
        "target_hz": 12.5
    }
    assert app_client.post("/api/v1/evs/baseline/stop", headers=h).json() == {
        "status": "error",
        "error": "Collect at least one second of baseline samples",
        "baseline_report": None,
    }
    assert app_client.post("/api/v1/evs/baseline/finalize", headers=h).json() == {
        "baseline": None,
        "baseline_report": None,
    }
    assert app_client.post("/api/v1/evs/baseline/start", headers=h).json() == {
        "status": "collecting"
    }
    added = app_client.post("/api/v1/evs/baseline/sample", headers=h, json={"voltages": [0.1, 0.2]})
    assert added.json() == {"samples_added": 2}
    ok_report = {
        "evaluated_windows": 1,
        "accepted_windows": 1,
        "rejected_windows": 0,
        "accepted": True,
        "refusal_reason": None,
    }
    assert app_client.post("/api/v1/evs/baseline/finalize", headers=h).json() == {
        "baseline": {"alpha": 2.0},
        "baseline_report": ok_report,
    }
    assert app_client.post("/api/v1/evs/baseline/stop", headers=h).json() == {
        "status": "ok",
        "baseline_powers": {"alpha": 2.0},
        "baseline_report": ok_report,
    }
    assert scorers[0].target_hz == 12.5


def test_session_clock_runs_from_start_to_stop(
    app_client: TestClient, scorers: list[_RecordingScorer], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The summary duration is measured from session start; stop clears the clock."""
    h = _headers("alice")
    now = [100.0]
    monkeypatch.setattr("fluctara.api.v1.evs.monotonic", lambda: now[0])
    started = app_client.post("/api/v1/evs/session/start", headers=h, json={"hz": 8.0})
    assert started.json() == {"target_hz": 8.0, "status": "running"}
    now[0] = 130.0
    assert app_client.get("/api/v1/evs/session/summary", headers=h).json() == {
        "duration_s": 30.0,
        "samples": 0,
    }
    now[0] = 145.0
    stopped = app_client.post("/api/v1/evs/session/stop", headers=h).json()
    assert stopped == {"summary": {"duration_s": 45.0, "samples": 0}}
    assert app_client.get("/api/v1/evs/session/summary", headers=h).json()["duration_s"] == 0.0


def test_sample_routes_and_reset(app_client: TestClient, scorers: list[_RecordingScorer]) -> None:
    """Single and batch scoring, the last produced snapshot, samples listing and reset."""
    h = _headers("alice")
    app_client.post("/api/v1/evs/session/start", headers=h, json={"hz": 10.0})
    assert app_client.post("/api/v1/evs/sample", headers=h, json={"voltage": 0.5}).json() == {
        "snapshot": {"evs_score": 0.5, "index": 1.0}
    }
    scorers[0].snapshot_every = 2
    batch = app_client.post("/api/v1/evs/samples", headers=h, json={"voltages": [1.0, 2.0, 3.0]})
    assert batch.json() == {"snapshot": {"evs_score": 3.0, "index": 4.0}, "samples_processed": 3}
    silent = app_client.post("/api/v1/evs/samples", headers=h, json={"voltages": [4.0]})
    assert silent.json() == {"snapshot": None, "samples_processed": 1}
    assert app_client.get("/api/v1/evs/samples?n=2", headers=h).json() == {
        "samples": [{"evs_score": 3.0}, {"evs_score": 4.0}]
    }
    assert app_client.get("/api/v1/evs/snapshot", headers=h).json() == {
        "snapshot": {"evs_score": 4.0}
    }
    assert app_client.post("/api/v1/evs/reset", headers=h).json() == {"status": "reset"}
    assert scorers[0].resets == 1
    assert scorers[0].samples == []
    assert app_client.get("/api/v1/evs/session/summary", headers=h).json()["duration_s"] == 0.0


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
    scorers: list[_RecordingScorer],
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    """Voltage batches, history sizes and targets are bounded before any scorer is built."""
    response = app_client.request(method, path, headers=_headers("alice"), json=body)
    assert response.status_code == 422
    assert scorers == []


def test_every_route_answers_503_without_the_engine(
    app_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When no scorer can be built, every route says the engine is unavailable."""

    def unavailable() -> EvsAccount:
        raise RuntimeError("EVSScorer requires the compiled Rust extension")

    monkeypatch.setattr(evs_module, "accounts", AccountState(unavailable))
    h = _headers("alice")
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
        assert response.status_code == 503, path
        assert response.json()["detail"] == "Rust engine not available"


def test_routes_require_a_signed_in_account(app_client: TestClient) -> None:
    """Without a bearer token no scorer is reached."""
    assert app_client.get("/api/v1/evs/snapshot").status_code == 401


def test_default_factory_builds_a_real_scorer_or_reports_the_missing_engine() -> None:
    """The production factory builds an :class:`EVSScorer`, or raises without the engine."""
    from fluctara.evs.scorer import _HAS_RUST

    if _HAS_RUST:
        assert isinstance(evs_module._new_account().scorer, EVSScorer)
    else:
        with pytest.raises(RuntimeError, match="compiled Rust extension"):
            evs_module._new_account()
