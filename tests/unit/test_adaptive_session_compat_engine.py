# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive entrainment sessions driven by EEG samples
"""The adaptive session service driven only through its public session calls.

A session is created, given a baseline of ten in every band and fed the EEG samples
a headset would send. Alpha power and the dominant frequency place each response on
a known level, so every adaptation rule, trend and artifact rule is reached as a
client reaches it. Every test runs on the Python floor and, when the engine is
installed, on the compiled mean as well.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.orm import Session

from fluctara.intelligence import adaptive_session_compat as adaptive
from fluctara.intelligence.adaptive_session_compat import (
    FREQUENCY_BANDS,
    AdaptationMode,
    AdaptiveSessionCompatibilityService,
)
from tests.unit._module_copy import fresh_copy

IMPLEMENTATIONS = ["python", *(["native"] if adaptive._HAS_RUST else [])]


@pytest.fixture(autouse=True, params=IMPLEMENTATIONS)
def implementation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run every test against each implementation of the session mean."""
    if request.param == "python":
        monkeypatch.setattr(adaptive, "_HAS_RUST", False)
    return str(request.param)


def _eeg(alpha: float, dominant: float, *, quality: float = 0.95) -> dict[str, Any]:
    """Return an EEG sample: ten in every band but alpha, with the given dominant frequency."""
    powers = {band: 10.0 for band in FREQUENCY_BANDS}
    powers["alpha"] = alpha
    return {"band_powers": powers, "dominant_frequency": dominant, "signal_quality": quality}


SILENT: dict[str, Any] = {"band_powers": {band: 0.0 for band in FREQUENCY_BANDS}}
OPTIMAL = _eeg(30.0, 10.0)
STRONG = _eeg(12.0, 10.0)
MODERATE = _eeg(10.0, 10.0)
WEAK = _eeg(10.0, 12.5)
NO_RESPONSE = _eeg(2.0, 20.0)


def _session(
    service: AdaptiveSessionCompatibilityService,
    name: str,
    *,
    frequency: float = 10.0,
    intensity: float = 0.5,
) -> str:
    """Create, baseline and start an alpha session; return its id."""
    service.create_session(
        session_id=name,
        target_frequency=frequency,
        target_band="alpha",
        adaptation_mode=AdaptationMode.MODERATE,
        initial_intensity=intensity,
    )
    service.collect_baseline(name, eeg_samples=[_eeg(10.0, frequency)])
    service.start_session(name)
    return name


def _feed(
    service: AdaptiveSessionCompatibilityService, name: str, *samples: dict[str, Any]
) -> list[dict[str, Any]]:
    """Process ``samples`` in order and return each result."""
    return [service.process_eeg_sample(name, eeg_data=sample) for sample in samples]


def _adjustment(result: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """Return the adaptation a result applied, as (type, parameters)."""
    adaptation = result["adaptation"]
    if adaptation is None:
        return None
    return adaptation["adjustment_type"], adaptation["parameters"]


def test_each_response_level_meets_its_rule() -> None:
    """Weak and absent responses raise intensity, an optimal one eases it, moderate holds."""
    service = AdaptiveSessionCompatibilityService()
    name = _session(service, "levels")
    results = _feed(service, name, WEAK, NO_RESPONSE, OPTIMAL, MODERATE)
    assert [result["response"]["response_level"] for result in results] == [
        "weak",
        "no_response",
        "optimal",
        "moderate",
    ]
    assert [_adjustment(result) for result in results] == [
        ("intensity_increase", {"new_intensity": 0.56}),
        ("intensity_increase", {"new_intensity": 0.62}),
        ("intensity_decrease", {"new_intensity": 0.56}),
        None,
    ]
    assert results[-1]["response_trend"] == "improving"
    summary = service.stop_session(name)
    assert (summary["peak_response_level"], summary["total_adaptations"]) == ("optimal", 3)


def test_at_full_intensity_a_weak_response_moves_the_frequency_or_waits() -> None:
    """With no intensity left, a weak response nudges toward the dominant rhythm, if it can."""
    service = AdaptiveSessionCompatibilityService()
    name = _session(service, "full", intensity=1.0)
    (shifted,) = _feed(service, name, WEAK)
    assert _adjustment(shifted) == ("frequency_shift", {"new_frequency": 10.4})
    assert shifted["current_frequency"] == 10.4

    still = _session(service, "still", intensity=1.0)
    service.set_responsiveness(still, 0.0)
    (waiting,) = _feed(service, still, _eeg(4.0, 10.0))
    assert waiting["response"]["response_level"] == "weak"
    assert waiting["adaptation"] is None


def test_an_improving_strong_response_holds_and_a_declining_one_moves() -> None:
    """Rising strong responses hold the parameters; falling ones shift within the band."""
    service = AdaptiveSessionCompatibilityService()
    rising = _feed(service, _session(service, "rising"), MODERATE, MODERATE, STRONG, STRONG)
    assert [_adjustment(result) for result in rising[:3]] == [None, None, None]
    assert service.get_session_state("rising")["current_state"] == "holding"
    assert rising[3]["response_trend"] == "improving"
    assert _adjustment(rising[3]) == ("hold_steady", {"frequency": 10.0, "intensity": 0.5})

    falling = _feed(service, _session(service, "falling"), STRONG, STRONG, MODERATE, MODERATE)
    assert falling[3]["response_trend"] == "declining"
    assert _adjustment(falling[3]) == ("frequency_shift", {"new_frequency": 10.25})

    steady = _feed(service, _session(service, "steady"), *[MODERATE] * 4)
    assert (steady[3]["response_trend"], steady[3]["adaptation"]) == ("stable", None)

    edge_samples = [_eeg(12.0, 12.0), _eeg(12.0, 12.0), _eeg(10.0, 12.0), _eeg(10.0, 12.0)]
    edge = _feed(service, _session(service, "edge", frequency=12.0), *edge_samples)
    assert edge[3]["response_trend"] == "declining"
    assert edge[3]["adaptation"] is None


def test_low_quality_is_an_artifact_and_a_silent_spectrum_reads_as_equal_power(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Poor signals, zero-power snapshots, and owner session erasure follow their contracts."""
    service = AdaptiveSessionCompatibilityService()
    name = _session(service, "artifacts")
    (poor,) = _feed(service, name, _eeg(10.0, 10.0, quality=0.3))
    assert (poor["status"], poor["adaptation"]) == ("artifact_detected", None)
    assert service.get_session_state(name)["intensity"] == 0.5

    (silent,) = _feed(service, name, SILENT)
    assert silent["response"]["target_relative_power"] == round(1 / len(FREQUENCY_BANDS), 3)
    baseline = service.collect_baseline(name, eeg_samples=[_eeg(20.0, 10.0), _eeg(40.0, 10.0)])
    assert (baseline["baseline_samples"], baseline["average_powers"]["alpha"]) == (2, 30.0)
    (after,) = _feed(service, name, _eeg(45.0, 10.0))
    assert after["response"]["power_increase"] == 0.5

    assert adaptive._mean([]) == 0.0
    zero_snapshot = adaptive.EEGSnapshot(
        timestamp=datetime.now(UTC),
        band_powers={},
        dominant_frequency=0.0,
        signal_quality=1.0,
    )
    assert zero_snapshot.total_power == 0.0
    assert zero_snapshot.relative_power("alpha") == 0.0

    with monkeypatch.context() as patch, Session() as db:
        patch.setattr(adaptive, "_service", None)
        assert adaptive.forget_adaptive_sessions("alice", db) == 0
        singleton = adaptive.get_adaptive_session_service()
        assert adaptive.get_adaptive_session_service() is singleton
        singleton.create_session(
            session_id="s-a", target_frequency=10.0, target_band="alpha", owner="alice"
        )
        singleton.create_session(
            session_id="s-b", target_frequency=10.0, target_band="alpha", owner="bob"
        )
        assert adaptive.forget_adaptive_sessions("alice", db) == 1
        assert adaptive.forget_adaptive_sessions("alice", db) == 0
        assert singleton.get_session_state("s-b", owner="bob")["session_id"] == "s-b"
        with pytest.raises(adaptive.AdaptiveSessionNotFoundError):
            singleton.get_session_state("s-a", owner="alice")


def test_a_long_session_keeps_the_newest_thousand_snapshots() -> None:
    """The EEG history is bounded: the oldest snapshots go first."""
    service = AdaptiveSessionCompatibilityService()
    session = service.create_session(session_id="long", target_frequency=10.0, target_band="alpha")
    for _ in range(1001):
        service.process_eeg_sample("long", eeg_data=_eeg(10.0, 10.0, quality=0.3))
    assert len(session.eeg_history) == 1000


def test_without_the_engine_the_service_selects_the_python_mean(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the engine absent the module source selects the Python mean."""
    without = fresh_copy(adaptive, monkeypatch, modules={"fluctara_engine": None})
    assert without._HAS_RUST is False


if "native" in IMPLEMENTATIONS:

    def test_the_python_mean_and_the_engine_agree(monkeypatch: pytest.MonkeyPatch) -> None:
        """Both implementations give the same responses, averages and trends."""

        def run() -> list[dict[str, Any]]:
            service = AdaptiveSessionCompatibilityService()
            name = _session(service, "parity")
            results = _feed(
                service, name, WEAK, NO_RESPONSE, OPTIMAL, MODERATE, STRONG, STRONG, MODERATE
            )
            return [
                {key: value for key, value in result.items() if key != "response"}
                | {"level": result["response"]["response_level"]}
                for result in results
            ]

        monkeypatch.setattr(adaptive, "_HAS_RUST", True)
        native = run()
        monkeypatch.setattr(adaptive, "_HAS_RUST", False)
        floor = run()
        for got, expected in zip(floor, native, strict=True):
            assert got["level"] == expected["level"]
            assert got["avg_response"] == pytest.approx(expected["avg_response"])
            assert got["response_trend"] == expected["response_trend"]
