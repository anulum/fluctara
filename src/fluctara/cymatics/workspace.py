# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Versioned account-owned cymatic controls
"""Saved static studies contain replay controls, never playback permission or files."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from fluctara.cymatics.studies import ImageRequest


class CymaticsWorkspacePreferences(BaseModel):
    """The exact image controls an account explicitly elects to retain.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    schema_version : Literal['fluctara.cymatics-workspace.v1']
        Required workspace version; unknown versions are refused.
    image : ImageRequest
        A complete admitted static study and display controls. Supplied PCM,
        when present, is an explicitly saved numerical snapshot, not a file.
        Live-motion consent and playback state are deliberately not persisted.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: Literal["fluctara.cymatics-workspace.v1"]
    image: ImageRequest


class CymaticsWorkspaceResult(BaseModel):
    """Saved controls with explicit mathematical provenance and no delivery grant."""

    schema_version: Literal["fluctara.cymatics-workspace.v1"] = "fluctara.cymatics-workspace.v1"
    model_version: Literal["fluctara.cymatics.v2"] = "fluctara.cymatics.v2"
    basis: Literal["mathematical_study"] = "mathematical_study"
    qualified_visual_output: Literal[False] = False
    preferences: CymaticsWorkspacePreferences | None
