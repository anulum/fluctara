# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build-to-order offer contracts
"""What may be sold when the buyer configures the file rather than picking it.

A catalogue reviews artefacts: someone approves a finished file, and the file
is what ships. A configurator produces a combination nobody saw in advance, so
that review has nowhere to attach. Either every order waits for a human, which
is not a product, or a machine sets the approval flags, which empties them.

The resolution here is that the reviewed thing is the **envelope**, not the
artefact. A :class:`BuildOffer` names one protocol package, republishes a
subset of that package's declared adaptations as buyer-settable, and carries
the licence, tax, terms and delivery review once. Anything outside the envelope
is refused rather than escalated, because the package's own fallback policy is
``reject``.

Two properties are load-bearing and are asserted rather than assumed:

* An offer may only **narrow** the package it names. Widening a bound would let
  commercial pressure move a safety limit, so it fails validation.
* The delivered artefact is derived from the configuration, so the same
  configuration must yield the same digest. That is why the digest here uses
  :mod:`fluctara.canonical` rather than a local encoder.

This module describes what may be offered and what a buyer chose. It does not
take payment, render audio, or authorise delivery.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.canonical import canonical_digest
from fluctara.contracts.protocol_package import (
    AdaptationProposal,
    EvidenceCeiling,
    ProposalSource,
    ProtocolPackageV1,
)

BUILD_OFFER_SCHEMA_V1: Literal["fluctara.build-offer.v1"] = "fluctara.build-offer.v1"
BUILD_CONFIGURATION_SCHEMA_V1: Literal["fluctara.build-configuration.v1"] = (
    "fluctara.build-configuration.v1"
)

MAX_PURCHASER_ADAPTATIONS = 32
MAX_LENGTH_BANDS = 8
MAX_FORMATS = 8
MAX_VISUAL_PROFILES = 32

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
VersionString = Annotated[str, Field(min_length=1, max_length=128)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
FiniteNumber = Annotated[float, Field(allow_inf_nan=False)]
PositiveNumber = Annotated[float, Field(gt=0.0, allow_inf_nan=False)]

#: Legacy CCW capped entrainment brightness here, and a purchased file plays on
#: a display nobody measured, so the cap is not negotiable per offer.
MAXIMUM_VISUAL_BRIGHTNESS = 0.8


class BuildOfferViolation(ValueError):
    """An offer, or a configuration against it, failed closed."""


class MediaKind(StrEnum):
    """What the buyer receives."""

    AUDIO_ONLY = "audio_only"
    AUDIO_VISUAL = "audio_visual"


class DeliveryFormat(StrEnum):
    """Exact encodings a build may be delivered in.

    Each names its own parameters: a format is a contract with the buyer, and
    "MP3" alone does not say whether the beat survived. 320 kbps constant
    measured 78.71 dB against the 24-bit master where 128 kbps reached 26.03.
    """

    WAV_48000_24 = "wav_48000_24"
    FLAC_48000_24 = "flac_48000_24"
    MP3_320_CBR = "mp3_320_cbr"
    MP4_H264_AAC = "mp4_h264_aac"


AUDIO_FORMATS = frozenset(
    {
        DeliveryFormat.WAV_48000_24,
        DeliveryFormat.FLAC_48000_24,
        DeliveryFormat.MP3_320_CBR,
    }
)
VIDEO_FORMATS = frozenset({DeliveryFormat.MP4_H264_AAC})


class FrozenModel(BaseModel):
    """Closed immutable base for build-to-order records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


def _aware(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} requires a UTC offset")
    return value.astimezone(UTC)


class PurchaserAdaptation(FrozenModel):
    """One package adaptation republished as a buyer-settable control.

    ``label`` is what the configurator shows. It states the quantity, never an
    outcome: a control named for an effect sells the effect.
    """

    adaptation_id: Identifier
    label: Annotated[str, Field(min_length=1, max_length=96)]
    unit_ucum: Identifier
    minimum: FiniteNumber
    maximum: FiniteNumber
    default: FiniteNumber
    step: PositiveNumber

    @model_validator(mode="after")
    def coherent_control(self) -> Self:
        """Require ordered bounds and a default the configurator can reach."""

        if self.maximum < self.minimum:
            raise ValueError("adaptation maximum must not be below minimum")
        if not self.minimum <= self.default <= self.maximum:
            raise ValueError("adaptation default must lie within its own bounds")
        return self

    def admits(self, value: float) -> bool:
        """Return whether ``value`` is reachable through this control."""

        if not self.minimum <= value <= self.maximum:
            return False
        offsets = round((value - self.minimum) / self.step)
        return abs(self.minimum + offsets * self.step - value) <= self.step * 1e-9


class VisualBound(FrozenModel):
    """What a purchased video may do on a display nobody measured.

    A downloadable file plays on unknown hardware, so it can never carry the
    instrument-derived calibration the live visual executor requires. It
    therefore does not carry a visual dose, and full-field flicker — the
    stimulus that calibration exists to bound — is not offered at all.
    """

    profiles: tuple[Identifier, ...] = Field(min_length=1, max_length=MAX_VISUAL_PROFILES)
    width: Annotated[int, Field(ge=256, le=7680)]
    height: Annotated[int, Field(ge=256, le=4320)]
    frame_rate_hz: Annotated[int, Field(ge=24, le=120)]
    maximum_brightness: Annotated[float, Field(gt=0.0, le=MAXIMUM_VISUAL_BRIGHTNESS)]
    full_field_flicker: Literal[False] = False
    calibrated_visual_dose: Literal[False] = False

    @model_validator(mode="after")
    def unique_profiles(self) -> Self:
        """Require a stable, duplicate-free profile list."""

        if len(set(self.profiles)) != len(self.profiles):
            raise ValueError("visual profiles must be unique")
        return self


class OfferReview(FrozenModel):
    """The review floor, held once for the envelope rather than per artefact.

    Every field here was already a property of the offer and not of any one
    file; the catalogue simply recorded it per file because a shelf has files.
    ``owner_approved`` is the exception that must stay human: no tool may set
    it, and an offer without it cannot be published.
    """

    owner_approved: bool
    reviewer_id: Identifier
    reviewed_at: datetime
    consumer_terms_version: VersionString
    media_licence_version: VersionString
    tax_reviewed: bool
    purchase_recovery_verified: bool
    delivery_verified_formats: tuple[DeliveryFormat, ...] = Field(max_length=MAX_FORMATS)

    @field_validator("reviewed_at")
    @classmethod
    def aware_reviewed_at(cls, value: datetime) -> datetime:
        """Normalise the review timestamp to UTC."""

        return _aware(value, "reviewed_at")

    @model_validator(mode="after")
    def unique_verified_formats(self) -> Self:
        """Require a duplicate-free verified-delivery list."""

        if len(set(self.delivery_verified_formats)) != len(self.delivery_verified_formats):
            raise ValueError("delivery_verified_formats must be unique")
        return self


class LengthBand(FrozenModel):
    """One priced duration range.

    Length and media kind are the dimensions that survive from the catalogue's
    pricing: with the file built to order there is no per-title price left to
    set, and a price that varied by configuration would be personalised.
    """

    sku_id: Identifier
    minimum_minutes: Annotated[int, Field(ge=1, le=600)]
    maximum_minutes: Annotated[int, Field(ge=1, le=600)]
    currency: Currency
    audio_amount_minor: Annotated[int, Field(ge=0, le=999_999_999)]
    audio_visual_amount_minor: Annotated[int, Field(ge=0, le=999_999_999)] | None = None

    @model_validator(mode="after")
    def ordered_band(self) -> Self:
        """Require an ordered duration range."""

        if self.maximum_minutes < self.minimum_minutes:
            raise ValueError("length band maximum must not be below minimum")
        return self

    def admits(self, minutes: int) -> bool:
        """Return whether ``minutes`` falls inside this band."""

        return self.minimum_minutes <= minutes <= self.maximum_minutes


class BuildOffer(FrozenModel):
    """One reviewed envelope a buyer may configure inside."""

    schema_id: Literal["fluctara.build-offer.v1"] = Field(
        default=BUILD_OFFER_SCHEMA_V1,
        alias="schema",
        serialization_alias="schema",
    )
    offer_id: Identifier
    programme_id: Identifier
    public_name: Annotated[str, Field(min_length=1, max_length=96)]
    description: Annotated[str, Field(min_length=1, max_length=1024)]
    package_id: Identifier
    package_version: VersionString
    package_sha256: Digest
    evidence_ceiling: EvidenceCeiling
    media_kinds: tuple[MediaKind, ...] = Field(min_length=1, max_length=2)
    formats: tuple[DeliveryFormat, ...] = Field(min_length=1, max_length=MAX_FORMATS)
    purchaser_adaptations: tuple[PurchaserAdaptation, ...] = Field(
        default=(),
        max_length=MAX_PURCHASER_ADAPTATIONS,
    )
    length_bands: tuple[LengthBand, ...] = Field(min_length=1, max_length=MAX_LENGTH_BANDS)
    visual: VisualBound | None = None
    review: OfferReview

    @model_validator(mode="after")
    def coherent_offer(self) -> Self:
        """Require an internally consistent, non-overlapping, deliverable offer."""

        kinds = set(self.media_kinds)
        if len(kinds) != len(self.media_kinds):
            raise ValueError("media kinds must be unique")
        if len(set(self.formats)) != len(self.formats):
            raise ValueError("formats must be unique")

        ids = tuple(item.adaptation_id for item in self.purchaser_adaptations)
        if len(set(ids)) != len(ids):
            raise ValueError("purchaser adaptations must be unique")

        skus = tuple(band.sku_id for band in self.length_bands)
        if len(set(skus)) != len(skus):
            raise ValueError("length band SKUs must be unique")
        ordered = sorted(self.length_bands, key=lambda band: band.minimum_minutes)
        for lower, upper in zip(ordered, ordered[1:], strict=False):
            if upper.minimum_minutes <= lower.maximum_minutes:
                raise ValueError("length bands must not overlap")

        offers_video = MediaKind.AUDIO_VISUAL in kinds
        if offers_video and self.visual is None:
            raise ValueError("an audio-visual offer must declare its visual bounds")
        if not offers_video and self.visual is not None:
            raise ValueError("visual bounds require an audio-visual media kind")
        if offers_video and not VIDEO_FORMATS & set(self.formats):
            raise ValueError("an audio-visual offer must deliver a video format")
        if not offers_video and VIDEO_FORMATS & set(self.formats):
            raise ValueError("a video format requires an audio-visual media kind")
        if not AUDIO_FORMATS & set(self.formats):
            raise ValueError("every offer must deliver at least one audio format")
        if offers_video and any(
            band.audio_visual_amount_minor is None for band in self.length_bands
        ):
            raise ValueError("an audio-visual offer must price every length band")

        unverified = sorted(
            item.value for item in set(self.formats) - set(self.review.delivery_verified_formats)
        )
        if unverified:
            raise ValueError(f"formats offered without verified delivery: {unverified}")
        return self

    def band_for(self, minutes: int) -> LengthBand | None:
        """Return the length band containing ``minutes``, if any."""

        for band in self.length_bands:
            if band.admits(minutes):
                return band
        return None

    def adaptation(self, adaptation_id: str) -> PurchaserAdaptation | None:
        """Return the buyer-settable control with ``adaptation_id``, if any."""

        for item in self.purchaser_adaptations:
            if item.adaptation_id == adaptation_id:
                return item
        return None


class BuildConfiguration(FrozenModel):
    """Exactly what one buyer chose, and the offer revision they chose it in."""

    schema_id: Literal["fluctara.build-configuration.v1"] = Field(
        default=BUILD_CONFIGURATION_SCHEMA_V1,
        alias="schema",
        serialization_alias="schema",
    )
    offer_id: Identifier
    offer_sha256: Digest
    media_kind: MediaKind
    length_minutes: Annotated[int, Field(ge=1, le=600)]
    formats: tuple[DeliveryFormat, ...] = Field(min_length=1, max_length=MAX_FORMATS)
    settings: tuple[AdaptationProposal, ...] = Field(
        default=(),
        max_length=MAX_PURCHASER_ADAPTATIONS,
    )

    @model_validator(mode="after")
    def coherent_configuration(self) -> Self:
        """Require unique formats and buyer-attributed, ordered settings."""

        if len(set(self.formats)) != len(self.formats):
            raise ValueError("formats must be unique")
        ids = tuple(item.adaptation_id for item in self.settings)
        if len(set(ids)) != len(ids):
            raise ValueError("settings must name each adaptation once")
        if ids != tuple(sorted(ids)):
            raise ValueError("settings must be ordered by adaptation identifier")
        for item in self.settings:
            if item.source is not ProposalSource.PURCHASER:
                raise ValueError("a build configuration carries only purchaser proposals")
        return self


def build_offer_digest(offer: BuildOffer) -> str:
    """Return the digest a configuration cites to pin the offer it was made in."""

    return canonical_digest(offer.model_dump(mode="json", by_alias=True))


def build_configuration_digest(configuration: BuildConfiguration) -> str:
    """Return the digest that identifies one exact build.

    Two buyers who configure the same thing share this digest, so custody can
    address the rendered file by it rather than rendering twice.
    """

    return canonical_digest(configuration.model_dump(mode="json", by_alias=True))


def validate_offer_against_package(offer: BuildOffer, package: ProtocolPackageV1) -> None:
    """Fail closed unless ``offer`` only narrows the package it names.

    An offer that widened a bound would move a safety limit for commercial
    reasons while still citing the package that set it, so widening is refused
    here rather than caught downstream by the compiler.
    """

    if package.package_id != offer.package_id or package.version != offer.package_version:
        raise BuildOfferViolation("offer names a different package than the one supplied")
    if package.package_sha256 != offer.package_sha256:
        raise BuildOfferViolation("offer pins a different package revision")
    if package.evidence_ceiling is not offer.evidence_ceiling:
        raise BuildOfferViolation("offer states a different evidence ceiling than its package")

    rules = {rule.adaptation_id: rule for rule in package.allowed_adaptations}
    for control in offer.purchaser_adaptations:
        rule = rules.get(control.adaptation_id)
        if rule is None:
            raise BuildOfferViolation(
                f"offer exposes an adaptation the package does not declare: {control.adaptation_id}"
            )
        if rule.unit_ucum != control.unit_ucum:
            raise BuildOfferViolation(
                f"offer restates adaptation {control.adaptation_id} in a different unit"
            )
        if control.minimum < rule.minimum or control.maximum > rule.maximum:
            raise BuildOfferViolation(
                f"offer widens the declared bounds of adaptation {control.adaptation_id}"
            )


def require_publishable(offer: BuildOffer) -> None:
    """Fail closed unless every review the envelope stands on is present."""

    review = offer.review
    missing = [
        name
        for name, present in (
            ("owner_approved", review.owner_approved),
            ("tax_reviewed", review.tax_reviewed),
            ("purchase_recovery_verified", review.purchase_recovery_verified),
        )
        if not present
    ]
    if missing:
        raise BuildOfferViolation(f"offer is not publishable; missing: {sorted(missing)}")


def resolve_configuration(
    offer: BuildOffer,
    configuration: BuildConfiguration,
    *,
    offer_sha256: str | None = None,
) -> tuple[LengthBand, tuple[AdaptationProposal, ...]]:
    """Return the priced band and the proposals a compiler may apply.

    Every rejection here is a refusal, never a correction: a value outside the
    envelope means the configurator and the offer disagree, and silently moving
    it into range would sell something other than what was shown.
    """

    require_publishable(offer)
    expected = offer_sha256 if offer_sha256 is not None else build_offer_digest(offer)
    if configuration.offer_id != offer.offer_id:
        raise BuildOfferViolation("configuration names a different offer")
    if configuration.offer_sha256 != expected:
        raise BuildOfferViolation("configuration was made against a superseded offer revision")
    if configuration.media_kind not in set(offer.media_kinds):
        raise BuildOfferViolation("offer does not sell this media kind")

    unavailable = sorted(item.value for item in set(configuration.formats) - set(offer.formats))
    if unavailable:
        raise BuildOfferViolation(f"offer does not deliver: {unavailable}")
    wants_video = bool(VIDEO_FORMATS & set(configuration.formats))
    if wants_video and configuration.media_kind is not MediaKind.AUDIO_VISUAL:
        raise BuildOfferViolation("a video format requires an audio-visual configuration")
    if configuration.media_kind is MediaKind.AUDIO_VISUAL and not wants_video:
        raise BuildOfferViolation("an audio-visual configuration must take a video format")

    band = offer.band_for(configuration.length_minutes)
    if band is None:
        raise BuildOfferViolation("no priced length band covers the requested duration")
    if (
        configuration.media_kind is MediaKind.AUDIO_VISUAL
        and band.audio_visual_amount_minor is None
    ):
        raise BuildOfferViolation("length band carries no audio-visual price")

    for setting in configuration.settings:
        control = offer.adaptation(setting.adaptation_id)
        if control is None:
            raise BuildOfferViolation(
                f"configuration sets an adaptation the offer does not expose: "
                f"{setting.adaptation_id}"
            )
        if not control.admits(setting.value):
            raise BuildOfferViolation(
                f"value for {setting.adaptation_id} is outside the offer's control"
            )
    return band, configuration.settings


def amount_minor(band: LengthBand, media_kind: MediaKind) -> int:
    """Return the immutable, non-personalised price for one band and kind."""

    if media_kind is MediaKind.AUDIO_ONLY:
        return band.audio_amount_minor
    if band.audio_visual_amount_minor is None:
        raise BuildOfferViolation("length band carries no audio-visual price")
    return band.audio_visual_amount_minor


__all__ = [
    "AUDIO_FORMATS",
    "BUILD_CONFIGURATION_SCHEMA_V1",
    "BUILD_OFFER_SCHEMA_V1",
    "MAXIMUM_VISUAL_BRIGHTNESS",
    "VIDEO_FORMATS",
    "BuildConfiguration",
    "BuildOffer",
    "BuildOfferViolation",
    "DeliveryFormat",
    "LengthBand",
    "MediaKind",
    "OfferReview",
    "PurchaserAdaptation",
    "VisualBound",
    "amount_minor",
    "build_configuration_digest",
    "build_offer_digest",
    "require_publishable",
    "resolve_configuration",
    "validate_offer_against_package",
]
