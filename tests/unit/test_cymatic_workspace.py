# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic saved snapshot contract
"""Verify versioned numerical snapshot replay without playback or delivery authority."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from fluctara.cymatics.studies import ImageRequest
from fluctara.cymatics.workspace import CymaticsWorkspacePreferences, CymaticsWorkspaceResult


def test_pcm_snapshot_roundtrip_preserves_values_and_source_kind() -> None:
    """A private JSON replay retains exact supplied PCM, dimensions and palette controls."""
    image = ImageRequest.model_validate(
        {
            "schema_version": "fluctara.cymatics-image.v1",
            "study": {"kind": "spectrum", "signal": [-1.0, 0.5, 0.0, 1.0], "sample_rate": 8},
            "width": 1024,
            "height": 8,
            "colour_scheme": "scpn",
        }
    )
    controls = CymaticsWorkspacePreferences(
        schema_version="fluctara.cymatics-workspace.v1", image=image
    )
    restored = CymaticsWorkspacePreferences.model_validate_json(controls.model_dump_json())
    assert restored == controls
    assert restored.image.study.model_dump()["signal"] == [-1.0, 0.5, 0.0, 1.0]
    receipt = CymaticsWorkspaceResult(preferences=restored)
    assert receipt.model_version == "fluctara.cymatics.v2"
    assert receipt.qualified_visual_output is False


def test_saved_workspace_requires_its_own_version() -> None:
    """An image format alone cannot be mistaken for a retained workspace document."""
    image = {"schema_version": "fluctara.cymatics-image.v1", "study": {"kind": "chladni"}}
    for version in [None, "fluctara.cymatics-image.v1", "fluctara.cymatics-workspace.v2"]:
        with pytest.raises(ValidationError):
            CymaticsWorkspacePreferences.model_validate({"schema_version": version, "image": image})
    with pytest.raises(ValidationError):
        CymaticsWorkspacePreferences.model_validate({"image": image})
