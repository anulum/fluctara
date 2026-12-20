# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Versioned cymatic image studies
"""Finite image controls reuse the numerical model's exact admission contracts."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from fluctara.cymatics.contracts import (
    ChladniRequest,
    FaradayRequest,
    LissajousRequest,
    OscilloscopeRequest,
    Phase,
    ResolutionRequest,
    SpectrumRequest,
)


class ColourScheme(StrEnum):
    """Six retained display palette identifiers, without physiological meaning."""

    CLASSIC = "classic"
    WATER = "water"
    GOLDEN = "golden"
    THERMAL = "thermal"
    CHAKRA = "chakra"
    SCPN = "scpn"


class ChladniStudy(ChladniRequest):
    """Signed unit-square modal study; frequency is only an annotation in hertz."""

    kind: Literal["chladni"] = "chladni"


class FaradayStudy(FaradayRequest):
    """Artistic polar J0 field with dimensionless amplitude and damping."""

    kind: Literal["faraday"] = "faraday"


class LissajousStudy(LissajousRequest):
    """Inclusive unit-square curve with cycles per turn and x phase in radians."""

    kind: Literal["lissajous"] = "lissajous"


class OscilloscopeStudy(OscilloscopeRequest):
    """Declared generated-tone trace with exact rate and duration, not live PCM."""

    kind: Literal["oscilloscope"] = "oscilloscope"


class SpectrumStudy(SpectrumRequest):
    """Explicit supplied PCM or generated tones; silence has no detected peak."""

    kind: Literal["spectrum"] = "spectrum"


class ScpnStudy(ResolutionRequest):
    """Static layer-to-mode mapping; phase is retained, unapplied annotation."""

    kind: Literal["scpn"] = "scpn"
    layer: int = Field(ge=1, le=16, strict=True)
    phase: Phase = 0.0


Study = Annotated[
    ChladniStudy | FaradayStudy | LissajousStudy | OscilloscopeStudy | SpectrumStudy | ScpnStudy,
    Field(discriminator="kind"),
]
"""Supported whole image-study union; unknown discriminators are refused."""


class ImageRequest(BaseModel):
    """A versioned still image with finite study controls and bounded pixel dimensions.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    schema_version : Literal['fluctara.cymatics-image.v1']
        Required exact wire version; no fallback for unknown versions.
    study : Study
        Existing model operation and its shared bounded parameters.
    width : int
        Opaque RGB output dimensions, independently from 8 to 1024 pixels.
    height : int
        Opaque RGB output dimensions, independently from 8 to 1024 pixels.
    colour_scheme : ColourScheme
        Styling only; does not affect numerical generation or qualification.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: Literal["fluctara.cymatics-image.v1"]
    study: Study
    width: int = Field(default=512, ge=8, le=1024, strict=True)
    height: int = Field(default=512, ge=8, le=1024, strict=True)
    colour_scheme: ColourScheme = ColourScheme.CLASSIC
