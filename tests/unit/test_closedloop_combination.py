# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The combination rule for concurrent EEG headsets
"""The pooled relative band rule: denominator, gamma, usability, weights, timing and focus."""

from __future__ import annotations

import math
from typing import Any

import pytest

from fluctara.closedloop import combination as combo


class _FixedAnalyzer:
    """Returns the same band powers for every window, so the rule's arithmetic is exact."""

    def __init__(self, powers: dict[str, float]) -> None:
        self.powers = powers

    def eeg_band_powers(self, window: list[float], sample_rate: float | None = None) -> Any:
        """Return the fixed band powers, whatever the window and rate."""
        del window, sample_rate
        return dict(self.powers)


POWERS = {"delta": 2.0, "theta": 3.0, "alpha": 4.0, "beta": 1.0, "smr": 0.5, "gamma": 6.0}
WINDOW = tuple(math.sin(i / 3.0) for i in range(256))


def _windows(stream: str, rate: float, channels: int, end: float, uncertainty: float = 0.0) -> Any:
    return combo.StreamWindows(
        stream=stream,
        source_kind="brainflow.eeg",
        rate_hz=rate,
        channel_ids=tuple(f"c{i}" for i in range(channels)),
        windows=tuple(WINDOW for _ in range(channels)),
        window_end_s=end,
        uncertainty_s=uncertainty,
    )


def test_the_denominator_is_delta_to_beta_and_excludes_smr_and_gamma() -> None:
    """Relative powers divide by delta + theta + alpha + beta (0.5–30 Hz) only."""
    relative = combo.channel_relative_powers(_FixedAnalyzer(POWERS), WINDOW, 256.0)
    assert relative is not None
    assert relative["alpha"] == pytest.approx(4.0 / 10.0)
    assert relative["smr"] == pytest.approx(0.5 / 10.0)
    assert relative["gamma"] == pytest.approx(6.0 / 10.0)


def test_gamma_is_reported_only_from_200_hz() -> None:
    """Below 200 Hz part of 30–100 Hz lies above Nyquist, so gamma is left out."""
    low = combo.channel_relative_powers(_FixedAnalyzer(POWERS), WINDOW, 199.0)
    assert low is not None and "gamma" not in low
    profiles = [
        p
        for p in (
            combo.stream_profile(_FixedAnalyzer(POWERS), _windows("a", 256.0, 2, 1.0)),
            combo.stream_profile(_FixedAnalyzer(POWERS), _windows("b", 128.0, 2, 1.0)),
        )
        if p is not None
    ]
    combined, _ = combo.pool(profiles)
    assert "gamma" not in combined


@pytest.mark.parametrize(
    "window",
    [(), tuple([1.0] * 256), (*WINDOW[:-1], math.nan)],
    ids=["empty", "flat", "dropout"],
)
def test_an_empty_flat_or_non_finite_channel_is_unusable(window: tuple[float, ...]) -> None:
    """No window, a flat (disconnected) one and one with a dropout give no relative powers."""
    assert combo.channel_relative_powers(_FixedAnalyzer(POWERS), window, 256.0) is None


def test_a_channel_with_missing_or_zero_band_powers_is_unusable() -> None:
    """A band the analyser does not report, or no power at all, makes the channel unusable."""
    missing = {k: v for k, v in POWERS.items() if k != "beta"}
    assert combo.channel_relative_powers(_FixedAnalyzer(missing), WINDOW, 256.0) is None
    without_smr = {k: v for k, v in POWERS.items() if k != "smr"}
    assert combo.channel_relative_powers(_FixedAnalyzer(without_smr), WINDOW, 256.0) is None
    zero = dict.fromkeys(POWERS, 0.0)
    assert combo.channel_relative_powers(_FixedAnalyzer(zero), WINDOW, 256.0) is None


def test_streams_are_weighted_by_their_share_of_usable_channels() -> None:
    """Each usable channel counts once, so an 8-channel headset outweighs a 4-channel one 2:1."""
    eight = combo.stream_profile(_FixedAnalyzer(POWERS), _windows("eight", 256.0, 8, 1.0))
    alpha_heavy = dict(POWERS, alpha=9.0)
    four = combo.stream_profile(_FixedAnalyzer(alpha_heavy), _windows("four", 256.0, 4, 1.0))
    assert eight is not None and four is not None
    combined, weights = combo.pool([eight, four])
    assert weights == {"eight": pytest.approx(8 / 12), "four": pytest.approx(4 / 12)}
    expected_alpha = (8 * (4.0 / 10.0) + 4 * (9.0 / 15.0)) / 12
    assert combined["alpha"] == pytest.approx(expected_alpha)


@pytest.mark.parametrize(
    ("end", "uncertainty", "reason"),
    [
        (10.0, 0.0, None),
        (8.49, 0.0, "stale"),
        (10.0, 0.3, "clock_uncertain"),
        (9.45, 0.0, "unaligned"),
        (9.55, 0.0, None),
    ],
)
def test_the_timing_rules_at_their_boundaries(
    end: float, uncertainty: float, reason: str | None
) -> None:
    """Stale beyond 1.5 s, uncertain beyond a quarter window, unaligned below half overlap."""
    windows = _windows("s", 256.0, 1, end, uncertainty)
    assert combo.timing_exclusion(windows, clock_s=10.0, newest_end_s=10.0) == reason


def test_focus_is_the_relative_alpha_over_theta_ratio_capped_at_one() -> None:
    """Focus is alpha / (theta + 0.01) on relative powers, never above 1."""
    assert combo.focus_from_relative(0.2, 0.39) == pytest.approx(0.5)
    assert combo.focus_from_relative(0.9, 0.1) == 1.0
    assert combo.focus_from_relative(0.0, 0.5) == 0.0


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("TP9", "TP9"),
        ("Fp1.", "Fp1"),
        ("eeg.Fz", "Fz"),
        ("FCz", "FCz"),
        ("eeg.channel.3", None),
        ("", None),
        (None, None),
        ("FFC1h", None),
    ],
)
def test_an_electrode_label_is_read_from_a_site_or_a_channel_name(
    name: str | None, label: str | None
) -> None:
    """EDF padding and dotted prefixes are removed; a row number is not a label."""
    assert combo.electrode_label(name) == label


@pytest.mark.parametrize(
    ("label", "region"),
    [
        ("Fp1", "frontal"),
        ("AF7", "frontal"),
        ("Fz", "frontal"),
        ("FC3", "central"),
        ("Cz", "central"),
        ("FT7", "temporal"),
        ("T7", "temporal"),
        ("TP9", "temporal"),
        ("CP3", "parietal"),
        ("Pz", "parietal"),
        ("PO7", "occipital"),
        ("Oz", "occipital"),
        ("Iz", "occipital"),
        ("A1", None),
        ("M2", None),
        (None, None),
    ],
)
def test_two_letter_prefixes_decide_the_region_before_one_letter_ones(
    label: str | None, region: str | None
) -> None:
    """FC is central and FT temporal, not frontal; ear and mastoid sites have no region."""
    assert combo.region_of(label) == region


def test_regions_pool_their_usable_channels_and_unknown_channels_are_only_counted() -> None:
    """A region's profile is the mean of its channels; a channel without a site has no region."""
    windows = combo.StreamWindows(
        stream="cap",
        source_kind="brainflow.eeg",
        rate_hz=256.0,
        channel_ids=("c0", "c1", "c2", "c3"),
        windows=(WINDOW, WINDOW, WINDOW, WINDOW),
        window_end_s=1.0,
        uncertainty_s=0.0,
        channel_sites=("O1", "O2", "Cz", None),
    )
    profile = combo.stream_profile(_FixedAnalyzer(POWERS), windows)
    assert profile is not None
    regions = combo.pool_regions([profile])
    assert set(regions) == {"occipital", "central", "unknown"}
    assert regions["occipital"]["n_channels"] == 2
    assert regions["occipital"]["profile"]["alpha"] == pytest.approx(4.0 / 10.0)
    assert regions["unknown"] == {"n_channels": 1, "streams": ["cap"]}
    assert "profile" not in regions["unknown"]
