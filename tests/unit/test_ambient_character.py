# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ambient source character measurement tests
"""Hold the measurement to signals whose answer is known in advance."""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio.ambient_character import (
    MODULATION_BAND_HZ,
    SourceCharacter,
    characterise,
    modulation_slope,
    spectral_centroid_hz,
    variation,
)
from fluctara.audio.ambient_stream import AmbientSpan

RATE = 8_000


def span(frame_count: int) -> AmbientSpan:
    """Return a span whose identity is irrelevant because the stream is injected."""
    return AmbientSpan(
        source_id="synthetic",
        source_version="1.0.0",
        sample_rate_hz=RATE,
        start_frame=0,
        frame_count=frame_count,
    )


def inject(
    monkeypatch: pytest.MonkeyPatch, samples: npt.NDArray[np.float32], block: int = 1_000
) -> None:
    """Feed `characterise` a known signal instead of a rendered source.

    The measurement is what is under test, not the generator, and an injected
    signal has an answer that can be stated in advance. It also means these tests
    need no native engine and therefore never skip.
    """

    def fake(
        _span: AmbientSpan, *_: object, **__: object
    ) -> Iterator[tuple[int, npt.NDArray[np.float32]]]:
        for start in range(0, samples.size, block):
            yield start, samples[start : start + block]

    monkeypatch.setattr("fluctara.audio.ambient_character.stream_source", fake)


class TestVariation:
    """A dimensionless figure, so level and timbre series are comparable."""

    def test_a_constant_series_does_not_vary(self) -> None:
        """The defining case: a source that never changes reports zero."""
        assert variation([0.5, 0.5, 0.5]) == 0.0

    def test_variation_is_relative_to_the_mean(self) -> None:
        """A source is not livelier merely for being louder."""
        assert variation([1.0, 2.0, 3.0]) == pytest.approx(variation([10.0, 20.0, 30.0]))

    def test_an_empty_series_reports_no_variation(self) -> None:
        """A span too short to hold one window is not a fluctuating one."""
        assert variation([]) == 0.0

    def test_a_silent_series_reports_no_variation(self) -> None:
        """Dividing by a zero mean would report infinite liveliness for silence."""
        assert variation([0.0, 0.0]) == 0.0


class TestCentroid:
    """One number for timbre, checked against signals whose timbre is known."""

    def test_a_pure_tone_sits_at_its_own_frequency(self) -> None:
        """The strongest available check: the answer is the tone."""
        frames = np.arange(RATE, dtype=np.float64)
        tone = np.sin(2 * np.pi * 1_000.0 * frames / RATE).astype(np.float32)
        assert spectral_centroid_hz(tone, RATE) == pytest.approx(1_000.0, rel=0.02)

    def test_a_higher_tone_reports_a_higher_centroid(self) -> None:
        """Ordering must be preserved, which a normalisation error would break."""
        frames = np.arange(RATE, dtype=np.float64)
        low = np.sin(2 * np.pi * 500.0 * frames / RATE).astype(np.float32)
        high = np.sin(2 * np.pi * 2_000.0 * frames / RATE).astype(np.float32)
        assert spectral_centroid_hz(low, RATE) < spectral_centroid_hz(high, RATE)

    def test_silence_has_no_centroid_rather_than_an_arbitrary_one(self) -> None:
        """Silence has no timbre; reporting one would be an invented figure."""
        assert spectral_centroid_hz(np.zeros(256, dtype=np.float32), RATE) == 0.0


class TestModulationSlope:
    """Where a source's variation lives across timescales."""

    def test_an_unstructured_envelope_has_no_slope(self) -> None:
        """White modulation is equally present at every rate, so the fit is flat.

        This is the shape a stationary generator produces, and it is what the
        evolving source has to move away from.
        """
        rng = np.random.default_rng(11)
        envelope = rng.normal(1.0, 0.1, 4_096)
        assert abs(modulation_slope(envelope, 0.25)) < 0.2

    def test_a_slowly_drifting_envelope_has_a_negative_slope(self) -> None:
        """More movement the longer you wait is exactly what 1/f means."""
        steps = np.random.default_rng(5).normal(0.0, 1.0, 4_096)
        drift = np.cumsum(steps)
        assert modulation_slope(drift, 0.25) < -1.0

    def test_a_series_too_short_to_fit_reports_no_slope(self) -> None:
        """A number fitted from three points would be a fabricated figure."""
        assert modulation_slope([1.0, 2.0, 3.0], 0.25) == 0.0

    def test_a_nonsensical_hop_reports_no_slope(self) -> None:
        """Without a spacing there are no frequencies to fit against."""
        assert modulation_slope([1.0] * 64, 0.0) == 0.0

    def test_a_band_with_too_few_points_reports_no_slope(self) -> None:
        """A hop so coarse that the band holds nothing must not be extrapolated."""
        assert modulation_slope([1.0, 2.0] * 8, 10_000.0) == 0.0

    def test_the_fitted_band_is_the_one_a_listener_perceives_as_movement(self) -> None:
        """Stated so a change to the band is a deliberate change to the figure."""
        assert MODULATION_BAND_HZ == (0.001, 1.0)


class TestCharacterise:
    """The whole measurement, over signals with a known answer."""

    def test_a_stationary_signal_reports_almost_no_variation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The v1.0.0 shape: steady noise, flat level, flat timbre."""
        rng = np.random.default_rng(3)
        inject(monkeypatch, rng.normal(0.0, 0.2, 40 * RATE).astype(np.float32))
        result = characterise(span(40 * RATE), window_seconds=4.0, hop_seconds=0.25)
        assert result.windows == 10
        assert result.rms_variation < 0.02
        assert result.centroid_variation < 0.02

    def test_a_signal_that_swells_reports_the_variation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The upgrade's shape: the same noise under a slow amplitude envelope."""
        rng = np.random.default_rng(3)
        frames = np.arange(40 * RATE)
        swell = 1.0 + 0.9 * np.sin(2 * np.pi * frames / (20.0 * RATE))
        inject(monkeypatch, (rng.normal(0.0, 0.2, frames.size) * swell).astype(np.float32))
        result = characterise(span(40 * RATE), window_seconds=4.0, hop_seconds=0.25)
        assert result.rms_variation > 0.2

    def test_a_signal_that_changes_colour_reports_it_in_the_centroid(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Level and timbre are reported separately because they move separately."""
        frames = np.arange(40 * RATE, dtype=np.float64)
        sweeping = np.sin(2 * np.pi * (200.0 + 1_500.0 * frames / frames.size) * frames / RATE)
        inject(monkeypatch, sweeping.astype(np.float32))
        result = characterise(span(40 * RATE), window_seconds=4.0, hop_seconds=0.25)
        assert result.centroid_variation > 0.2
        assert result.rms_variation < 0.05

    def test_a_span_shorter_than_one_window_reports_no_windows(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reporting a figure from a partial window would describe padding."""
        inject(monkeypatch, np.ones(RATE, dtype=np.float32))
        result = characterise(span(RATE), window_seconds=30.0, hop_seconds=0.25)
        assert result.windows == 0
        assert result.rms_mean == 0.0
        assert result.centroid_mean_hz == 0.0

    @pytest.mark.parametrize(
        ("window_seconds", "hop_seconds"), [(1.0, 0.0), (0.1, 0.25), (1.0, 1e-9)]
    )
    def test_a_division_that_cannot_be_measured_is_refused(
        self, window_seconds: float, hop_seconds: float
    ) -> None:
        """A window narrower than a hop would measure the hop, not the window."""
        with pytest.raises(ValueError, match="at least one"):
            characterise(span(RATE), window_seconds=window_seconds, hop_seconds=hop_seconds)

    def test_the_result_states_every_figure_it_was_asked_for(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A partially filled record would read as a measurement that succeeded."""
        rng = np.random.default_rng(9)
        inject(monkeypatch, rng.normal(0.0, 0.2, 40 * RATE).astype(np.float32))
        result = characterise(span(40 * RATE), window_seconds=4.0, hop_seconds=0.25)
        assert isinstance(result, SourceCharacter)
        assert result.rms_mean > 0.0
        assert result.centroid_mean_hz > 0.0
