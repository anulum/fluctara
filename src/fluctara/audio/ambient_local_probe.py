# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded-interval probe observation over an existing capture
"""Observe one integrity probe over a named interval of a capture already taken.

The measurement is the native engine's; nothing here computes a spectrum. This
carries the request across, validates the answer against the contract, and
refuses to invent one when the engine is absent — a synthetic observation would
be indistinguishable from a real one in the evidence it produces.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from fluctara.contracts.ambient_local_observation import (
    LocalProbeObservation,
    ObservationInterval,
)


class NativeProbeUnavailableError(RuntimeError):
    """Raised when the native engine is not installed.

    Deliberately distinct from a measurement failure: an absent engine must
    never be reported as an observation, and the caller has to be able to tell
    the two apart without reading a message.
    """


def observe_interval(
    probe: Mapping[str, Any],
    carrier: Sequence[Sequence[float]],
    reconstructed: Sequence[Sequence[float]],
    bed: Sequence[Sequence[float]],
    sample_rate_hz: int,
    interval: ObservationInterval,
) -> LocalProbeObservation:
    """Observe `probe` over `interval` of an already-captured signal.

    Parameters
    ----------
    probe : Mapping[str, Any]
        Integrity probe as the native crate defines it. Its schema is owned
        there and validated there; mirroring it here would only give the two a
        way to disagree.
    carrier : Sequence[Sequence[float]]
        Channel-major reference signal.
    reconstructed : Sequence[Sequence[float]]
        Channel-major signal to compare against the reference, on the same
        frames.
    bed : Sequence[Sequence[float]]
        Channel-major masker. Pass silence when no bed is present; the spectral
        margin is then measured against nothing, which is what it should say.
    sample_rate_hz : int
        Rate both signals were captured at.
    interval : ObservationInterval
        The bounded interval to observe.

    Returns
    -------
    LocalProbeObservation
        The observation, whose `spectral` field is absent when the interval was
        too short to have earned it.

    Raises
    ------
    NativeProbeUnavailableError
        The native engine is not installed.

    Notes
    -----
    ``ValueError`` — The engine refused the request, or its answer did not satisfy
    the contract.
    """
    try:
        from fluctara_engine import py_observe_probe_interval
    except ImportError as error:
        raise NativeProbeUnavailableError(
            "the native engine is required for interval observation"
        ) from error

    answer = py_observe_probe_interval(
        json.dumps(dict(probe)),
        [list(channel) for channel in carrier],
        [list(channel) for channel in reconstructed],
        [list(channel) for channel in bed],
        sample_rate_hz,
        interval.model_dump_json(),
    )
    return LocalProbeObservation.model_validate_json(answer)
