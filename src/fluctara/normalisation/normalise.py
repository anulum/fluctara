# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device-Stream Normalisation
"""Map any device stream into one entrainment-control space, quality-weighted.

This is the layer that makes "adapt to any device" real rather than aspirational:
whatever the montage, rate or gain a headset delivers, the controller downstream
sees signals at a single control rate, in a single robustly-scaled amplitude space,
each carrying a usability weight in ``[0, 1]``. Every channel is quality-scored on
its raw form (:func:`~fluctara.normalisation.quality.channel_quality`, where
electrode failures are still visible), then resampled to the control rate
(:func:`~fluctara.normalisation.resample.resample_to`) and standardised by its own
robust scale so a Muse µV lead and a raw-ADC OpenBCI channel become comparable.

The resulting per-channel weights are exactly what a weighted coherence read wants:
they feed straight into :func:`fluctara.replay.validate_coherence` in place of the
uniform weighting, so a dead or hummed channel no longer votes equally.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from fluctara.normalisation.quality import ChannelQuality, channel_quality
from fluctara.normalisation.resample import resample_to

_MAD_TO_STD = 1.4826  # MAD → Gaussian-consistent standard-deviation estimate
_SCALE_FLOOR = 1e-9


@dataclass(frozen=True)
class NormalisedStream:
    """A device stream mapped onto the common control space with per-channel weights."""

    signals: npt.NDArray[np.float64]
    rate_hz: float
    quality: tuple[ChannelQuality, ...]

    @property
    def quality_weights(self) -> tuple[float, ...]:
        """Per-channel usability weights in ``[0, 1]`` (feed weighted coherence)."""
        return tuple(channel.weight for channel in self.quality)


def _robust_standardise(signal: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """Centre on the median and scale by robust (MAD) spread; zeros for a dead channel."""
    median = float(np.median(signal))
    scale = _MAD_TO_STD * float(np.median(np.abs(signal - median)))
    if scale < _SCALE_FLOOR:
        return np.zeros_like(signal)
    standardised: npt.NDArray[np.float64] = (signal - median) / scale
    return standardised


def normalise_stream(
    signals: Sequence[npt.NDArray[np.float64]],
    source_rate: float,
    *,
    target_rate: float,
    mains_hz: float = 50.0,
) -> NormalisedStream:
    """Normalise a same-rate multi-channel stream into the common control space.

    Parameters
    ----------
    signals : Sequence[npt.NDArray[np.float64]]
        One entry per channel, each 1-D and sampled at ``source_rate``. Channels may
        differ in length; the resampled outputs are trimmed to a common length.
    source_rate : float
        The stream's sampling rate in hertz.
    target_rate : float
        The control-space rate every channel is brought to.
    mains_hz : float
        Mains frequency for the line-noise quality probe.

    Returns
    -------
    NormalisedStream

    Raises
    ------
    ValueError
        If no channels are given or any channel is empty.
    """
    if len(signals) == 0:
        raise ValueError("no channels to normalise")

    qualities: list[ChannelQuality] = []
    resampled: list[npt.NDArray[np.float64]] = []
    for channel in signals:
        values = np.asarray(channel, dtype=np.float64)
        if values.size == 0:
            raise ValueError("channel is empty")
        qualities.append(channel_quality(values, source_rate, mains_hz=mains_hz))
        resampled.append(_robust_standardise(resample_to(values, source_rate, target_rate)))

    length = min(channel.size for channel in resampled)
    stacked = np.array([channel[:length] for channel in resampled], dtype=np.float64)
    return NormalisedStream(signals=stacked, rate_hz=target_rate, quality=tuple(qualities))
