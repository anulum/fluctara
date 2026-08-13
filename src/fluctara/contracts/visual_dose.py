# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Instrument-derived visual display calibration contracts
"""Exact optical metrology evidence required by the browser visual executor."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=96, pattern=r"^[a-z0-9][a-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
FinitePositive = Annotated[float, Field(gt=0.0, allow_inf_nan=False)]


class FrozenModel(BaseModel):
    """Closed immutable base for the visual-dose contracts."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class VisualTransferPoint(FrozenModel):
    """One instrument-measured mapping from browser drive to emitted light."""

    drive: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
    luminance_cd_m2: FinitePositive
    cie_x: Annotated[float, Field(gt=0.0, lt=1.0, allow_inf_nan=False)]
    cie_y: Annotated[float, Field(gt=0.0, lt=1.0, allow_inf_nan=False)]

    @model_validator(mode="after")
    def valid_chromaticity(self) -> Self:
        """Require CIE 1931 x/y coordinates inside the physical locus plane."""

        if self.cie_x + self.cie_y >= 1.0:
            raise ValueError("CIE x + y must be below one")
        return self


class VisualGeometry(FrozenModel):
    """Measured viewing geometry and ambient illuminance for one setup."""

    viewing_distance_m: Annotated[float, Field(ge=0.1, le=10.0, allow_inf_nan=False)]
    horizontal_field_deg: Annotated[float, Field(gt=0.0, le=180.0, allow_inf_nan=False)]
    vertical_field_deg: Annotated[float, Field(gt=0.0, le=180.0, allow_inf_nan=False)]
    ambient_illuminance_lx: Annotated[float, Field(ge=0.0, le=1_000_000.0, allow_inf_nan=False)]


class VisualRefreshEnvelope(FrozenModel):
    """Instrument-observed refresh bounds rather than a model-name assumption."""

    minimum_hz: Annotated[float, Field(ge=1.0, le=1_000.0, allow_inf_nan=False)]
    maximum_hz: Annotated[float, Field(ge=1.0, le=1_000.0, allow_inf_nan=False)]
    variable_refresh: bool

    @model_validator(mode="after")
    def ordered_rates(self) -> Self:
        """Require a coherent fixed or variable refresh interval."""

        if self.maximum_hz < self.minimum_hz:
            raise ValueError("maximum refresh must not be below minimum refresh")
        if not self.variable_refresh and self.maximum_hz != self.minimum_hz:
            raise ValueError("fixed-refresh evidence requires equal bounds")
        return self


class VisualMeasurementUncertainty(FrozenModel):
    """Expanded uncertainty retained with the optical and timing evidence."""

    luminance_percent: Annotated[float, Field(ge=0.0, le=100.0, allow_inf_nan=False)]
    chromaticity_xy: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
    timing_ms: Annotated[float, Field(ge=0.0, le=1_000.0, allow_inf_nan=False)]
    coverage_factor: Annotated[float, Field(ge=1.0, le=10.0, allow_inf_nan=False)]


class VisualCalibrationInput(FrozenModel):
    """Idempotent instrument output submitted for one exact qualified display."""

    idempotency_key: Identifier
    profile_id: Identifier
    expected_revision: Annotated[int, Field(ge=0)]
    display_id: Identifier
    display_fingerprint: Digest
    capability_revision: Annotated[int, Field(ge=1)]
    qualification_id: Identifier
    qualification_version: Annotated[int, Field(ge=1)]
    calibration_id: Identifier
    instrument_id: Identifier
    instrument_calibration_ref: Annotated[str, Field(min_length=1, max_length=256)]
    measured_at: datetime
    expires_at: datetime
    transfer: tuple[VisualTransferPoint, ...] = Field(min_length=3, max_length=256)
    geometry: VisualGeometry
    refresh: VisualRefreshEnvelope
    uncertainty: VisualMeasurementUncertainty

    @field_validator("measured_at", "expires_at")
    @classmethod
    def aware_time(cls, value: datetime) -> datetime:
        """Require offset-aware timestamps and normalize them to UTC."""

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("visual calibration timestamps require a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def coherent_measurement(self) -> Self:
        """Require full-range, monotonic, finite and non-expired metrology."""

        if self.expires_at <= self.measured_at:
            raise ValueError("visual calibration expiry must follow measurement")
        drives = tuple(point.drive for point in self.transfer)
        luminances = tuple(point.luminance_cd_m2 for point in self.transfer)
        if drives[0] != 0.0 or drives[-1] != 1.0:
            raise ValueError("visual transfer must include exact drive endpoints zero and one")
        if any(right <= left for left, right in zip(drives, drives[1:], strict=False)):
            raise ValueError("visual transfer drive values must increase strictly")
        if any(right <= left for left, right in zip(luminances, luminances[1:], strict=False)):
            raise ValueError("visual transfer luminance must increase strictly")
        return self


class VisualCalibrationProfile(FrozenModel):
    """Immutable owner-scoped revision consumed by the browser visual runtime."""

    schema_id: Literal["fluctara.visual-calibration-profile.v1"] = Field(
        default="fluctara.visual-calibration-profile.v1", alias="schema"
    )
    revision: Annotated[int, Field(ge=1)]
    profile_sha256: Digest
    input: VisualCalibrationInput
