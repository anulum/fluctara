# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Saved generator export dispatch
"""Use the same validated request models and public streams as existing generator APIs."""

from fluctara.audio.pcm_stream import BitDepth, PcmWavStream
from fluctara.contracts.studio_project import StudioSettings


def generator_wav_stream(settings: StudioSettings, bit_depth: BitDepth) -> PcmWavStream:
    """Dispatch an original saved generator using explicit export precision.

    Parameters
    ----------
    settings : StudioSettings
        Effective frozen settings validated and normalized by the project owner.
    bit_depth : {16, 24, 32}
        Explicit export precision; it never changes oscillator or attractor input.

    Returns
    -------
    PcmWavStream
        The existing public generator's measured bounded stereo WAV stream.

    Raises
    ------
    ValueError
        Current generator validation refuses the original settings or DSP diverges.
    """
    from fluctara.api.v1.audio import (
        BinauralChaosRequest,
        BinauralRequest,
        ChaosRequest,
        IsochronicChaosRequest,
        IsochronicRequest,
        NoiseRequest,
    )
    from fluctara.api.v1.audio_catalogue import generator_request_models
    from fluctara.audio.generator_streams import (
        binaural_chaos_stream,
        binaural_stream,
        chaos_stream,
        isochronic_chaos_stream,
        isochronic_stream,
        noise_stream,
    )

    model = generator_request_models()[settings.generator]
    request = model.model_validate({**settings.parameters, "bit_depth": bit_depth}, strict=True)
    arguments = request.model_dump()
    if isinstance(request, BinauralRequest):
        return binaural_stream(**arguments)
    if isinstance(request, IsochronicRequest):
        return isochronic_stream(**arguments)
    if isinstance(request, NoiseRequest):
        return noise_stream(**arguments)
    if isinstance(request, ChaosRequest):
        return chaos_stream(**arguments)
    if isinstance(request, BinauralChaosRequest):
        return binaural_chaos_stream(**arguments)
    # The closed saved-generator vocabulary and catalogue select the sixth model.
    assert isinstance(request, IsochronicChaosRequest)
    return isochronic_chaos_stream(**arguments)
