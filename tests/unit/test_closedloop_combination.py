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

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.closedloop import combination as combo
from tests.unit._optional import must

POWERS = {"delta": 2.0, "theta": 3.0, "alpha": 4.0, "beta": 1.0, "smr": 0.5, "gamma": 6.0}
WINDOW = tuple(math.sin(math.tau * 6.0 * i / 256) for i in range(256))
ALPHA = tuple(math.sin(math.tau * 10.0 * i / 256) for i in range(256))


def _windows(
    stream: str,
    rate: float,
    channels: int,
    end: float,
    uncertainty: float = 0.0,
    *,
    samples: tuple[float, ...] = WINDOW,
) -> combo.StreamWindows:
    """Build aligned channels of a sampled waveform with explicit timing uncertainty."""
    return combo.StreamWindows(
        stream=stream,
        source_kind="brainflow.eeg",
        rate_hz=rate,
        channel_ids=tuple(f"c{i}" for i in range(channels)),
        windows=(samples,) * channels,
        window_end_s=end,
        uncertainty_s=uncertainty,
    )


def test_the_denominator_is_delta_to_beta_and_excludes_smr_and_gamma() -> None:
    """Relative powers divide by delta + theta + alpha + beta (0.5–30 Hz) only."""
    relative = must(combo.relative_band_powers(POWERS, 256.0))
    assert relative["alpha"] == pytest.approx(4.0 / 10.0)
    assert relative["smr"] == pytest.approx(0.5 / 10.0)
    assert relative["gamma"] == pytest.approx(6.0 / 10.0)
    assert "gamma" not in must(combo.relative_band_powers(dict(POWERS, gamma=math.nan), 256.0))


def test_gamma_is_reported_only_from_200_hz() -> None:
    """The lower rate limits the common spectrum even when the other headset resolves gamma."""
    bio = BiometricsAnalyzer()
    low = must(combo.channel_relative_powers(bio, WINDOW, 199.0))
    high = must(combo.channel_relative_powers(bio, WINDOW, 200.0))
    assert "gamma" not in low and "gamma" in high
    profiles = [
        must(combo.stream_profile(bio, _windows("a", 256.0, 2, 1.0))),
        must(combo.stream_profile(bio, _windows("b", 128.0, 2, 1.0, samples=WINDOW[::2]))),
    ]
    assert profiles[0].gamma_sum is not None and profiles[1].gamma_sum is None
    combined, weights = combo.pool(profiles)
    assert "gamma" not in combined and weights == {"a": 0.5, "b": 0.5}


@pytest.mark.parametrize(
    "window",
    [(), tuple([1.0] * 256), (*WINDOW[:-1], math.nan)],
    ids=["empty", "flat", "dropout"],
)
def test_an_empty_flat_or_non_finite_channel_is_unusable(window: tuple[float, ...]) -> None:
    """No window, a flat electrode and a dropout all give no relative powers."""
    assert combo.channel_relative_powers(BiometricsAnalyzer(), window, 256.0) is None


def test_a_channel_with_missing_or_zero_band_powers_is_unusable() -> None:
    """Required bands must be available and the measured total must be positive."""
    for band in ("beta", "smr"):
        missing = {k: v for k, v in POWERS.items() if k != band}
        assert combo.relative_band_powers(missing, 256.0) is None
    assert combo.relative_band_powers(dict.fromkeys(POWERS, 0.0), 256.0) is None
    for invalid in (True, math.inf, 10**400):
        assert combo.relative_band_powers({**POWERS, "alpha": invalid}, 256.0) is None


def test_streams_are_weighted_by_their_share_of_usable_channels() -> None:
    """An eight-channel theta signal outweighs a four-channel alpha signal two to one."""
    bio = BiometricsAnalyzer()
    eight = must(combo.stream_profile(bio, _windows("eight", 256.0, 8, 1.0)))
    four = must(combo.stream_profile(bio, _windows("four", 256.0, 4, 1.0, samples=ALPHA)))
    combined, weights = combo.pool([eight, four])
    assert weights == {"eight": pytest.approx(8 / 12), "four": pytest.approx(4 / 12)}
    assert combined["theta"] == pytest.approx(2 / 3, abs=0.001)
    assert combined["alpha"] == pytest.approx(1 / 3, abs=0.001)
    assert combined["alpha"] == pytest.approx(
        (8 * eight.mean()["alpha"] + 4 * four.mean()["alpha"]) / 12
    )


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
        windows=(ALPHA, ALPHA, WINDOW, WINDOW),
        window_end_s=1.0,
        uncertainty_s=0.0,
        channel_sites=("O1", "O2", "Cz", None),
    )
    profile = combo.stream_profile(BiometricsAnalyzer(), windows)
    assert profile is not None
    regions = combo.pool_regions([profile])
    assert set(regions) == {"occipital", "central", "unknown"}
    assert regions["occipital"]["n_channels"] == 2
    assert regions["occipital"]["profile"]["alpha"] > 0.99
    assert regions["central"]["profile"]["theta"] > 0.99
    assert regions["unknown"] == {"n_channels": 1, "streams": ["cap"]}
    assert "profile" not in regions["unknown"]
