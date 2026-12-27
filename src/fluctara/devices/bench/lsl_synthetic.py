# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Synthetic LSL bench signal
"""Own the two-channel synthetic LSL signal for a bench recording."""

from __future__ import annotations

from threading import Event
from time import monotonic

from fluctara.devices.neuro.lsl_runtime import pylsl, require_local_lsl

_RATE_HZ = 256.0
_CHUNK_SIZE = 8


def open_synthetic_outlet(stream_name: str, stream_type: str) -> pylsl.StreamOutlet:
    """Advertise the generated EEG source in the recording process.

    Parameters
    ----------
    stream_name : str
        Name that the recording session will look up locally.
    stream_type : str
        LSL type advertised to the receiving adapter.

    Returns
    -------
    pylsl.StreamOutlet
        Two-channel outlet owned by this recording session.
    """
    require_local_lsl()
    info = pylsl.StreamInfo(
        stream_name, stream_type, 2, _RATE_HZ, pylsl.cf_float32, f"{stream_name}-src"
    )
    desc = info.desc()
    desc.append_child_value("manufacturer", "FluctaraBenchSynthetic")
    desc.append_child_value("model", stream_name)
    channels = desc.append_child("channels")
    for label in ("Fp1", "Fp2"):
        ch = channels.append_child("channel")
        ch.append_child_value("label", label)
        ch.append_child_value("type", "EEG")
        ch.append_child_value("unit", "V")
    return pylsl.StreamOutlet(info)


def publish_synthetic_samples(outlet: pylsl.StreamOutlet, ended: Event, duration_s: float) -> None:
    """Feed the inlet on the recording thread until it closes or its time runs out."""
    deadline = monotonic() + duration_s
    phase = 0
    while not ended.is_set() and (remaining := deadline - monotonic()) > 0:
        if outlet.have_consumers():
            chunk = [[(phase + i) * 1e-6, -(phase + i) * 1e-6] for i in range(_CHUNK_SIZE)]
            outlet.push_chunk(chunk)
            phase += _CHUNK_SIZE
        ended.wait(min(_CHUNK_SIZE / _RATE_HZ, remaining))
