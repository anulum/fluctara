# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Signal-Quality Normalisation
"""Map any device stream into one quality-weighted entrainment-control space.

Whatever rate, montage or gain a headset delivers, this layer resamples it to a
single control rate, standardises each channel by its own robust scale, and scores a
per-channel usability weight so a dead or mains-hummed electrode no longer votes
equally downstream. :func:`normalise_stream` is the entry point; the weights it
produces feed :func:`fluctara.replay.validate_coherence` directly.
"""

from __future__ import annotations

from fluctara.normalisation.normalise import NormalisedStream, normalise_stream
from fluctara.normalisation.quality import ChannelQuality, channel_quality
from fluctara.normalisation.resample import resample_to

__all__ = [
    "ChannelQuality",
    "NormalisedStream",
    "channel_quality",
    "normalise_stream",
    "resample_to",
]
