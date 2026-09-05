# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Aggregate captured-window observation contracts
"""Bind several native probes to one capture without issuing a scene permit."""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.contracts.ambient_playback import AmbientInterval, Digest

Attenuation = Annotated[float, Field(ge=-120, le=0, allow_inf_nan=False)]


class AmbientWindowProbe(BaseModel):
    """One spectral/temporal target observed over the entire aggregate window."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    probe_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    kind: Literal["binaural", "isochronic"]
    carrier_hz: float = Field(ge=20, le=20_000, allow_inf_nan=False)
    secondary_carrier_hz: float | None = Field(default=None, ge=20, le=20_100)
    modulation_hz: float | None = Field(default=None, ge=0.1, le=100)

    def cycle_frequency(self) -> Decimal:
        """Return the declared cycle frequency.

        Returns
        -------
        decimal.Decimal
            Pulse frequency or absolute binaural frequency difference in hertz.

        Raises
        ------
        ValueError
            Probe fields conflict or the cycle is outside 0.1–100 hertz.
        """
        if self.kind == "binaural":
            if self.secondary_carrier_hz is None or self.modulation_hz is not None:
                raise ValueError("binaural probe requires only a secondary carrier")
            frequency = abs(Decimal(str(self.secondary_carrier_hz)) - Decimal(str(self.carrier_hz)))
        else:
            if self.modulation_hz is None or self.secondary_carrier_hz is not None:
                raise ValueError("isochronic probe requires only modulation")
            frequency = Decimal(str(self.modulation_hz))
        if not Decimal("0.1") <= frequency <= Decimal(100):
            raise ValueError("probe cycle must be 0.1 to 100 hertz")
        return frequency


class AmbientWindowRequest(AmbientInterval):
    """Observe a post-route capture at fixed bed-route attenuation.

    Metadata bytes are hash-bound provenance, not a trusted plan interpretation.
    Probes describe the aggregate signal, not isolated scene stems. Time-varying
    output routes, local transition margins and runtime admission are not covered.
    """

    model_config = ConfigDict(
        frozen=True,
        json_schema_extra={
            "allOf": [
                {
                    "if": {"properties": {"sample_rate_hz": {"const": rate}}},
                    "then": {
                        "properties": {"frame_count": {"minimum": 2 * rate, "maximum": 40 * rate}}
                    },
                }
                for rate in (44_100, 48_000)
            ]
        },
    )
    schema_version: Literal["fluctara.ambient-window-request.v1"]
    frame_count: int = Field(ge=1, le=1_920_000)
    carrier_pcm_sha256: Digest
    capture_metadata_sha256: Digest
    probes: tuple[AmbientWindowProbe, ...] = Field(min_length=1, max_length=64)
    bed_gain_db: Attenuation = -30.0
    bed_route_gain_db: tuple[Attenuation, Attenuation] = (0.0, 0.0)

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        """Bound allocation and require four cycles of every aggregate probe."""
        if self.sample_rate_hz not in (44_100, 48_000):
            raise ValueError("unsupported ambient sample rate")
        if not 2 * self.sample_rate_hz <= self.frame_count <= 40 * self.sample_rate_hz:
            raise ValueError("window requires two to forty seconds")
        if self.start_frame + self.frame_count > 2**53 - 1:
            raise ValueError("window exceeds safe frame range")
        if len({probe.probe_id for probe in self.probes}) != len(self.probes):
            raise ValueError("duplicate probe identifier")
        for probe in self.probes:
            if self.frame_count < math.ceil(4 * self.sample_rate_hz / probe.cycle_frequency()):
                raise ValueError("window requires four cycles of each probe")
        return self
