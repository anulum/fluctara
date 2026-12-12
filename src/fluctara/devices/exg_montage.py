# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow ExG montage
"""Connection-scoped ExG labels for shared physical BrainFlow rows."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

from fluctara.devices.frames import SignalChannel

ExgModality = Literal["eeg", "emg", "ecg", "eog"]
EXG_DESCRIPTOR_KEYS: dict[ExgModality, str] = {
    "eeg": "eeg_channels",
    "emg": "emg_channels",
    "ecg": "ecg_channels",
    "eog": "eog_channels",
}
_EXG_MEASURES = frozenset(f"{modality}.potential" for modality in EXG_DESCRIPTOR_KEYS)


class BrainFlowExgChannel(BaseModel):
    """Identify a board preset, physical data row and its electrode modality.

    Attributes
    ----------
    preset : int
        BrainFlow preset index. The default preset is zero.
    row : int
        Physical row index in the preset's board data matrix.
    modality : ExgModality
        Electrode modality declared by the caller for that row.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    preset: Annotated[int, Field(strict=True, ge=0, le=2)] = 0
    row: Annotated[int, Field(strict=True, ge=0, le=65_535)]
    modality: ExgModality


class BrainFlowExgMontage(
    RootModel[Annotated[tuple[BrainFlowExgChannel, ...], Field(min_length=1, max_length=64)]]
):
    """Hold the immutable channel assignments for one device connection."""

    model_config = ConfigDict(frozen=True)

    @model_validator(mode="after")
    def unique_rows(self) -> Self:
        """Reject more than one modality assignment for the same preset and row."""
        if len({(entry.preset, entry.row) for entry in self.root}) != len(self.root):
            raise ValueError("BrainFlow ExG montage repeats a preset and row")
        return self

    def for_preset(self, preset: int) -> dict[int, ExgModality]:
        """Return the row assignments for one BrainFlow preset.

        Parameters
        ----------
        preset : int
            BrainFlow preset index.

        Returns
        -------
        dict[int, ExgModality]
            Physical row indices mapped to the selected modalities.
        """
        return {entry.row: entry.modality for entry in self.root if entry.preset == preset}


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
