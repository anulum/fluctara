# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Limits of the EVS scorer
"""The scorer refuses settings that would take the memory of the process."""

from __future__ import annotations

import math
from typing import Any

import pytest

from fluctara.evs.scorer import MAX_BASELINE_SECONDS, MAX_WINDOW_SAMPLES, EVSScorer

fluctara_engine = pytest.importorskip("fluctara_engine")


def _alpha(count: int) -> list[float]:
    return [20.0 * math.sin(2.0 * math.pi * 10.0 * i / 64.0) for i in range(count)]


@pytest.mark.parametrize(
    ("settings", "refusal"),
    [
        ({"window_seconds": 31.0}, "window_seconds must be a number from 0.5 to 30 s"),
        ({"window_seconds": math.nan}, "window_seconds must be a number from 0.5 to 30 s"),
        ({"window_seconds": True}, "window_seconds must be a number from 0.5 to 30 s"),
        ({"update_interval_ms": 1}, "update_interval_ms must be a number from 100 to 60000 ms"),
        (
            {"artifact_threshold_uv": "150"},
            "artifact_threshold_uv must be a number from 1 to 10000 µV",
        ),
        (
            {"sample_rate": 30_000.0},
            f"a window of 5 s holds more than {MAX_WINDOW_SAMPLES} samples at this sample rate",
        ),
    ],
    ids=["long", "nan", "bool", "fast", "text", "rate"],
)
def test_a_setting_out_of_range_is_refused(settings: dict[str, Any], refusal: str) -> None:
    """The refusal names the setting and its range before the engine reserves anything."""
    with pytest.raises(ValueError) as refused:
        EVSScorer(**settings)
    assert str(refused.value) == refusal


def test_the_engine_itself_refuses_the_same_window() -> None:
    """A caller of the compiled scorer meets the limit that :class:`EVSScorer` checks first."""
    longest = MAX_WINDOW_SAMPLES / 4096.0
    fluctara_engine.RustEVSScorer(sample_rate=4096.0, window_seconds=longest)
    with pytest.raises(ValueError, match=f"at most {MAX_WINDOW_SAMPLES} samples"):
        fluctara_engine.RustEVSScorer(sample_rate=4096.0, window_seconds=longest + 0.001)


def test_a_rate_that_makes_the_window_too_long_leaves_the_scorer_as_it_is() -> None:
    """``retune`` and ``sibling`` build an engine too, so they hold the same limit."""
    scorer = EVSScorer(sample_rate=256.0)
    scorer.set_target(10.0)
    for build in (scorer.retune, scorer.sibling):
        with pytest.raises(ValueError, match="holds more than 131072 samples"):
            build(30_000.0)
    assert (scorer.sample_rate, scorer.target_hz) == (256.0, 10.0)


def test_a_baseline_holds_ten_minutes_whichever_way_it_is_fed() -> None:
    """Samples beyond the limit are left out; a new collection starts from nothing."""
    scorer = EVSScorer(sample_rate=64.0, window_seconds=1.0)
    longest = MAX_BASELINE_SECONDS * 64
    scorer.start_baseline()
    assert scorer.add_baseline_samples(_alpha(longest - 2)) is True
    assert scorer.add_baseline_samples([1.0, 1.0, 1.0]) is False
    assert scorer.add_sample(1.0) is None
    scorer.add_baseline_sample(1.0)
    assert scorer.samples_added == longest
    scorer.add_baseline_sample(1.0)
    assert scorer.add_sample(1.0) is None
    assert scorer.add_samples([1.0]) == []
    assert scorer.samples_added == longest
    assert scorer.finalize_baseline() is not None
    report = scorer.last_baseline_report()
    # Half-overlapping windows of 64 samples over the ten minutes.
    assert report is not None and report["evaluated_windows"] == (longest - 64) // 32 + 1
    for restart in (scorer.start_baseline, scorer.reset):
        restart()
        scorer.start_baseline()
        assert scorer.add_baseline_samples(_alpha(longest)) is True


def test_a_baseline_that_is_not_collected_takes_nothing() -> None:
    """Outside a collection the samples are ignored, however many there are."""
    scorer = EVSScorer(sample_rate=64.0)
    assert scorer.add_baseline_samples([0.0] * (MAX_BASELINE_SECONDS * 64 + 1)) is True
    assert scorer.finalize_baseline() is None
