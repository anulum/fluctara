# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow ExG montage request contracts
"""Connection-scoped ExG labels for shared physical BrainFlow rows.

The request models live with the contracts so that the HTTP and WebSocket routers can name
them without importing the device package, whose import loads the catalogue, the
orchestrator and the adapters.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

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
    model_config
        Pydantic validation settings for the request.
    preset : Annotated[int, Field(strict=True, ge=0, le=2)]
        BrainFlow preset index. The default preset is zero.
    row : Annotated[int, Field(strict=True, ge=0, le=65535)]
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
