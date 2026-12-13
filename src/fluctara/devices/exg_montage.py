# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow ExG montage
"""Connection-scoped ExG labels for shared physical BrainFlow rows.

The request models are defined in :mod:`fluctara.contracts.exg_montage`, so routers can name
them without loading the device package. This module applies a montage to channel
descriptors and keeps the models importable under their device-package name.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace

from fluctara.contracts.exg_montage import (
    _EXG_MEASURES,
    EXG_DESCRIPTOR_KEYS,
    BrainFlowExgChannel,
    BrainFlowExgMontage,
    ExgModality,
)
from fluctara.devices.frames import SignalChannel

__all__ = [
    "EXG_DESCRIPTOR_KEYS",
    "BrainFlowExgChannel",
    "BrainFlowExgMontage",
    "ExgModality",
    "apply_brainflow_exg_montage",
]


def apply_brainflow_exg_montage(
    rows: Sequence[int],
    channels: Sequence[SignalChannel],
    assignments: Mapping[int, ExgModality],
    advertised_rows: Mapping[ExgModality, Collection[int]],
    eeg_sites: Mapping[int, str],
) -> list[SignalChannel]:
    """Relabel shared ExG rows while retaining their original units and order.

    An override must name a row already admitted by the board's unit policy.
    The live descriptor must list that row under at least two ExG modalities,
    including the one requested. Non-ExG and unavailable rows are refused.

    Parameters
    ----------
    rows : Sequence[int]
        Physical indices already admitted by the board's unit policy.
    channels : Sequence[SignalChannel]
        Channel descriptors in the same order as ``rows``.
    assignments : Mapping[int, ExgModality]
        Requested modality per physical row.
    advertised_rows : Mapping[ExgModality, Collection[int]]
        ExG row lists from the installed BrainFlow preset descriptor.
    eeg_sites : Mapping[int, str]
        The board's known EEG body sites, indexed by physical row.

    Returns
    -------
    list[SignalChannel]
        Channel descriptors after the requested changes.

    Raises
    ------
    ValueError
        An assignment names a missing, unverified or incompatible row.
    """
    positions = {row: index for index, row in enumerate(rows)}
    relabelled = list(channels)
    for row, modality in assignments.items():
        index = positions.get(row)
        aliases = {kind for kind, indices in advertised_rows.items() if row in indices}
        if (
            index is None
            or len(aliases) < 2
            or modality not in aliases
            or channels[index].measure_id not in _EXG_MEASURES
        ):
            raise ValueError(
                f"BrainFlow row {row} does not support the requested {modality} montage"
            )
        relabelled[index] = replace(
            channels[index],
            channel_id=f"{modality}.channel.{row}",
            measure_id=f"{modality}.potential",
            body_site=eeg_sites.get(row) if modality == "eeg" else None,
        )
    return relabelled
