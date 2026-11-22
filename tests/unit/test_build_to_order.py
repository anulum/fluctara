# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build-to-order offer contract tests
"""What the envelope must refuse, since refusing is the whole of its job."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.build_to_order import (
    BuildConfiguration,
    BuildOffer,
    BuildOfferViolation,
    DeliveryFormat,
    LengthBand,
    MediaKind,
    OfferReview,
    PurchaserAdaptation,
    VisualBound,
    amount_minor,
    build_configuration_digest,
    build_offer_digest,
    require_publishable,
    resolve_configuration,
    validate_offer_against_package,
)
from fluctara.contracts.protocol_package import (
    AdaptationProposal,
    ProposalSource,
    ProtocolPackageV1,
)

PACKAGE_FIXTURE = Path("tests/fixtures/protocol_package_v1_examples.json")

#: The one adaptation the fixture package declares, and its declared ceiling.
PACKAGE_ADAPTATION = "audio.pressure.target"
PACKAGE_MAXIMUM = 0.04

REVIEWED_AT = datetime(2026, 8, 29, 6, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def package() -> ProtocolPackageV1:
    examples = cast(dict[str, Any], json.loads(PACKAGE_FIXTURE.read_text(encoding="utf-8")))
    return ProtocolPackageV1.model_validate(examples["package_v1"])


def review(**overrides: Any) -> OfferReview:
    values: dict[str, Any] = {
        "owner_approved": True,
        "reviewer_id": "owner.miroslav",
        "reviewed_at": REVIEWED_AT,
        "consumer_terms_version": "2026-08-01",
        "media_licence_version": "2026-08-01",
        "tax_reviewed": True,
        "purchase_recovery_verified": True,
        "delivery_verified_formats": (
            DeliveryFormat.WAV_48000_24,
            DeliveryFormat.FLAC_48000_24,
            DeliveryFormat.MP3_320_CBR,
            DeliveryFormat.MP4_H264_AAC,
        ),
    }
    values.update(overrides)
    return OfferReview(**values)


def visual(**overrides: Any) -> VisualBound:
    values: dict[str, Any] = {
        "profiles": ("cymatics.chladni", "spiral.right"),
        "width": 1920,
        "height": 1080,
        "frame_rate_hz": 60,
        "maximum_brightness": 0.8,
    }
    values.update(overrides)
    return VisualBound(**values)


def offer(package: ProtocolPackageV1, **overrides: Any) -> BuildOffer:
    values: dict[str, Any] = {
        "offer_id": "offer.focus",
        "programme_id": "programme.focus",
        "public_name": "Focus, 14 Hz beat",
        "description": "A configurable session built on the focus package.",
        "package_id": package.package_id,
        "package_version": package.version,
        "package_sha256": package.package_sha256,
        "evidence_ceiling": package.evidence_ceiling,
        "media_kinds": (MediaKind.AUDIO_ONLY,),
        "formats": (DeliveryFormat.MP3_320_CBR, DeliveryFormat.FLAC_48000_24),
        "purchaser_adaptations": (
            PurchaserAdaptation(
                adaptation_id=PACKAGE_ADAPTATION,
                label="Level",
                unit_ucum="Pa",
                minimum=0.0,
                maximum=0.02,
                default=0.01,
                step=0.005,
            ),
        ),
        "length_bands": (
            LengthBand(
                sku_id="sku.focus.short",
                minimum_minutes=10,
                maximum_minutes=20,
                currency="EUR",
                audio_amount_minor=400,
                audio_visual_amount_minor=700,
            ),
            LengthBand(
                sku_id="sku.focus.long",
                minimum_minutes=25,
                maximum_minutes=60,
                currency="EUR",
                audio_amount_minor=900,
                audio_visual_amount_minor=1500,
            ),
        ),
        "review": review(),
    }
    values.update(overrides)
    return BuildOffer(**values)


def configuration(built: BuildOffer, **overrides: Any) -> BuildConfiguration:
    values: dict[str, Any] = {
        "offer_id": built.offer_id,
        "offer_sha256": build_offer_digest(built),
        "media_kind": MediaKind.AUDIO_ONLY,
        "length_minutes": 30,
        "formats": (DeliveryFormat.MP3_320_CBR,),
        "settings": (
            AdaptationProposal(
                adaptation_id=PACKAGE_ADAPTATION,
                value=0.015,
                source=ProposalSource.PURCHASER,
            ),
        ),
    }
    values.update(overrides)
    return BuildConfiguration(**values)


# --- the envelope narrows its package, and may never widen it ----------------


def test_a_valid_offer_narrows_its_package(package: ProtocolPackageV1) -> None:
    built = offer(package)
    validate_offer_against_package(built, package)
    control = built.adaptation(PACKAGE_ADAPTATION)
    assert control is not None
    assert control.maximum < PACKAGE_MAXIMUM


def test_widening_a_declared_bound_is_refused(package: ProtocolPackageV1) -> None:
    """The commercial layer must not be able to move a safety limit."""

    built = offer(
        package,
        purchaser_adaptations=(
            PurchaserAdaptation(
                adaptation_id=PACKAGE_ADAPTATION,
                label="Level",
                unit_ucum="Pa",
                minimum=0.0,
                maximum=PACKAGE_MAXIMUM + 0.01,
                default=0.01,
                step=0.005,
            ),
        ),
    )
    with pytest.raises(BuildOfferViolation, match="widens"):
        validate_offer_against_package(built, package)


def test_exposing_an_undeclared_adaptation_is_refused(package: ProtocolPackageV1) -> None:
    built = offer(
        package,
        purchaser_adaptations=(
            PurchaserAdaptation(
                adaptation_id="audio.invented.control",
                label="Invented",
                unit_ucum="Pa",
                minimum=0.0,
                maximum=0.01,
                default=0.0,
                step=0.005,
            ),
        ),
    )
    with pytest.raises(BuildOfferViolation, match="does not declare"):
        validate_offer_against_package(built, package)


def test_restating_an_adaptation_in_another_unit_is_refused(
    package: ProtocolPackageV1,
) -> None:
    built = offer(
        package,
        purchaser_adaptations=(
            PurchaserAdaptation(
                adaptation_id=PACKAGE_ADAPTATION,
                label="Level",
                unit_ucum="dB",
                minimum=0.0,
                maximum=0.02,
                default=0.01,
                step=0.005,
            ),
        ),
    )
    with pytest.raises(BuildOfferViolation, match="different unit"):
        validate_offer_against_package(built, package)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("package_sha256", "0" * 64, "different package revision"),
        ("package_version", "9.9.9", "different package"),
        ("package_id", "package.audio.other", "different package"),
        ("evidence_ceiling", "exploratory", "different evidence ceiling"),
    ],
)
def test_offer_must_pin_the_package_it_names(
    package: ProtocolPackageV1, field: str, value: str, message: str
) -> None:
    built = offer(package, **{field: value})
    with pytest.raises(BuildOfferViolation, match=message):
        validate_offer_against_package(built, package)


# --- the offer must be internally deliverable --------------------------------


def test_overlapping_length_bands_are_refused(package: ProtocolPackageV1) -> None:
    with pytest.raises(ValidationError, match="must not overlap"):
        offer(
            package,
            length_bands=(
                LengthBand(
                    sku_id="sku.a",
                    minimum_minutes=10,
                    maximum_minutes=30,
                    currency="EUR",
                    audio_amount_minor=400,
                ),
                LengthBand(
                    sku_id="sku.b",
                    minimum_minutes=25,
                    maximum_minutes=60,
                    currency="EUR",
                    audio_amount_minor=900,
                ),
            ),
        )


def test_audio_visual_requires_visual_bounds_and_a_video_format(
    package: ProtocolPackageV1,
) -> None:
    with pytest.raises(ValidationError, match="must declare its visual bounds"):
        offer(
            package,
            media_kinds=(MediaKind.AUDIO_ONLY, MediaKind.AUDIO_VISUAL),
            formats=(DeliveryFormat.MP3_320_CBR, DeliveryFormat.MP4_H264_AAC),
        )
    with pytest.raises(ValidationError, match="must deliver a video format"):
        offer(
            package,
            media_kinds=(MediaKind.AUDIO_ONLY, MediaKind.AUDIO_VISUAL),
            visual=visual(),
        )


def test_visual_bounds_without_an_audio_visual_kind_are_refused(
    package: ProtocolPackageV1,
) -> None:
    with pytest.raises(ValidationError, match="require an audio-visual media kind"):
        offer(package, visual=visual())


def test_a_video_format_without_the_audio_visual_kind_is_refused(
    package: ProtocolPackageV1,
) -> None:
    with pytest.raises(ValidationError, match="requires an audio-visual media kind"):
        offer(package, formats=(DeliveryFormat.MP3_320_CBR, DeliveryFormat.MP4_H264_AAC))


def test_every_offer_must_deliver_an_audio_format(package: ProtocolPackageV1) -> None:
    with pytest.raises(ValidationError, match="at least one audio format"):
        offer(
            package,
            media_kinds=(MediaKind.AUDIO_VISUAL,),
            formats=(DeliveryFormat.MP4_H264_AAC,),
            visual=visual(),
        )


def test_offering_a_format_whose_delivery_is_unverified_is_refused(
    package: ProtocolPackageV1,
) -> None:
    with pytest.raises(ValidationError, match="without verified delivery"):
        offer(package, review=review(delivery_verified_formats=(DeliveryFormat.MP3_320_CBR,)))


def test_an_audio_visual_offer_must_price_every_band(package: ProtocolPackageV1) -> None:
    with pytest.raises(ValidationError, match="must price every length band"):
        offer(
            package,
            media_kinds=(MediaKind.AUDIO_VISUAL,),
            formats=(DeliveryFormat.MP3_320_CBR, DeliveryFormat.MP4_H264_AAC),
            visual=visual(),
            length_bands=(
                LengthBand(
                    sku_id="sku.only",
                    minimum_minutes=10,
                    maximum_minutes=60,
                    currency="EUR",
                    audio_amount_minor=400,
                ),
            ),
        )


# --- a purchased video plays on a display nobody measured --------------------


def test_a_purchased_video_carries_no_calibrated_dose_and_no_full_field_flicker() -> None:
    """Calibration cannot exist for an unknown display, so neither may the claim."""

    bound = visual()
    assert bound.calibrated_visual_dose is False
    assert bound.full_field_flicker is False
    with pytest.raises(ValidationError):
        visual(full_field_flicker=True)
    with pytest.raises(ValidationError):
        visual(calibrated_visual_dose=True)


def test_visual_brightness_is_capped() -> None:
    with pytest.raises(ValidationError):
        visual(maximum_brightness=0.81)


# --- publication requires the reviews the envelope stands on -----------------


@pytest.mark.parametrize("absent", ["owner_approved", "tax_reviewed", "purchase_recovery_verified"])
def test_publication_requires_every_review(package: ProtocolPackageV1, absent: str) -> None:
    built = offer(package, review=review(**{absent: False}))
    with pytest.raises(BuildOfferViolation, match=absent):
        require_publishable(built)


# --- a configuration is checked against the exact offer revision -------------


def test_a_valid_configuration_resolves_to_its_band(package: ProtocolPackageV1) -> None:
    built = offer(package)
    band, settings = resolve_configuration(built, configuration(built))
    assert band.sku_id == "sku.focus.long"
    assert amount_minor(band, MediaKind.AUDIO_ONLY) == 900
    assert settings[0].value == 0.015


def test_a_configuration_against_a_superseded_offer_is_refused(
    package: ProtocolPackageV1,
) -> None:
    """Repricing or renarrowing an offer must invalidate configurations of it."""

    built = offer(package)
    made_earlier = configuration(built)
    repriced = offer(
        package,
        length_bands=(
            LengthBand(
                sku_id="sku.focus.short",
                minimum_minutes=10,
                maximum_minutes=20,
                currency="EUR",
                audio_amount_minor=500,
                audio_visual_amount_minor=700,
            ),
            LengthBand(
                sku_id="sku.focus.long",
                minimum_minutes=25,
                maximum_minutes=60,
                currency="EUR",
                audio_amount_minor=1100,
                audio_visual_amount_minor=1500,
            ),
        ),
    )
    with pytest.raises(BuildOfferViolation, match="superseded"):
        resolve_configuration(repriced, made_earlier)


def test_a_configuration_naming_another_offer_is_refused(package: ProtocolPackageV1) -> None:
    built = offer(package)
    with pytest.raises(BuildOfferViolation, match="different offer"):
        resolve_configuration(built, configuration(built, offer_id="offer.other"))


def test_an_unsold_media_kind_is_refused(package: ProtocolPackageV1) -> None:
    built = offer(package)
    with pytest.raises(BuildOfferViolation, match="does not sell this media kind"):
        resolve_configuration(built, configuration(built, media_kind=MediaKind.AUDIO_VISUAL))


def test_an_undelivered_format_is_refused(package: ProtocolPackageV1) -> None:
    built = offer(package)
    with pytest.raises(BuildOfferViolation, match="does not deliver"):
        resolve_configuration(built, configuration(built, formats=(DeliveryFormat.WAV_48000_24,)))


def test_a_duration_no_band_covers_is_refused(package: ProtocolPackageV1) -> None:
    """The gap between bands is a refusal, not the nearest band."""

    built = offer(package)
    assert built.band_for(22) is None
    with pytest.raises(BuildOfferViolation, match="no priced length band"):
        resolve_configuration(built, configuration(built, length_minutes=22))


def test_setting_an_adaptation_the_offer_hides_is_refused(
    package: ProtocolPackageV1,
) -> None:
    built = offer(package, purchaser_adaptations=())
    with pytest.raises(BuildOfferViolation, match="does not expose"):
        resolve_configuration(built, configuration(built))


@pytest.mark.parametrize("value", [0.03, 0.013, -0.005])
def test_a_value_outside_the_control_is_refused_not_corrected(
    package: ProtocolPackageV1, value: float
) -> None:
    """Out of range, and off the step grid, are both disagreements not roundings."""

    built = offer(package)
    bad = configuration(
        built,
        settings=(
            AdaptationProposal(
                adaptation_id=PACKAGE_ADAPTATION,
                value=value,
                source=ProposalSource.PURCHASER,
            ),
        ),
    )
    with pytest.raises(BuildOfferViolation, match="outside the offer's control"):
        resolve_configuration(built, bad)


def test_an_unpublishable_offer_cannot_resolve_anything(package: ProtocolPackageV1) -> None:
    built = offer(package, review=review(owner_approved=False))
    with pytest.raises(BuildOfferViolation, match="owner_approved"):
        resolve_configuration(built, configuration(built))


@pytest.mark.parametrize(
    "source",
    [ProposalSource.PROFILE, ProposalSource.OPERATOR, ProposalSource.GENERATIVE],
)
def test_a_configuration_carries_only_purchaser_proposals(
    package: ProtocolPackageV1, source: ProposalSource
) -> None:
    """A receipt must not let a generated value pass as a person's choice."""

    built = offer(package)
    with pytest.raises(ValidationError, match="only purchaser proposals"):
        configuration(
            built,
            settings=(
                AdaptationProposal(adaptation_id=PACKAGE_ADAPTATION, value=0.015, source=source),
            ),
        )


# --- the digests must bind ---------------------------------------------------


def test_the_same_configuration_shares_a_digest(package: ProtocolPackageV1) -> None:
    """Custody addresses the render by this, so equal builds must collide."""

    built = offer(package)
    assert build_configuration_digest(configuration(built)) == build_configuration_digest(
        configuration(built)
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("length_minutes", 45),
        ("formats", (DeliveryFormat.FLAC_48000_24,)),
    ],
)
def test_changing_a_configuration_moves_its_digest(
    package: ProtocolPackageV1, field: str, value: Any
) -> None:
    built = offer(package)
    base = build_configuration_digest(configuration(built))
    assert build_configuration_digest(configuration(built, **{field: value})) != base


def test_changing_a_setting_moves_the_configuration_digest(
    package: ProtocolPackageV1,
) -> None:
    built = offer(package)
    base = build_configuration_digest(configuration(built))
    moved = configuration(
        built,
        settings=(
            AdaptationProposal(
                adaptation_id=PACKAGE_ADAPTATION,
                value=0.02,
                source=ProposalSource.PURCHASER,
            ),
        ),
    )
    assert build_configuration_digest(moved) != base


def test_the_offer_digest_moves_when_the_envelope_moves(
    package: ProtocolPackageV1,
) -> None:
    built = offer(package)
    narrower = offer(
        package,
        purchaser_adaptations=(
            PurchaserAdaptation(
                adaptation_id=PACKAGE_ADAPTATION,
                label="Level",
                unit_ucum="Pa",
                minimum=0.0,
                maximum=0.015,
                default=0.01,
                step=0.005,
            ),
        ),
    )
    assert build_offer_digest(narrower) != build_offer_digest(built)


def test_audio_visual_pricing_is_separate_and_may_be_absent() -> None:
    priced = LengthBand(
        sku_id="sku.x",
        minimum_minutes=10,
        maximum_minutes=20,
        currency="EUR",
        audio_amount_minor=400,
        audio_visual_amount_minor=700,
    )
    assert amount_minor(priced, MediaKind.AUDIO_ONLY) == 400
    assert amount_minor(priced, MediaKind.AUDIO_VISUAL) == 700
    audio_only = LengthBand(
        sku_id="sku.y",
        minimum_minutes=10,
        maximum_minutes=20,
        currency="EUR",
        audio_amount_minor=400,
    )
    with pytest.raises(BuildOfferViolation, match="no audio-visual price"):
        amount_minor(audio_only, MediaKind.AUDIO_VISUAL)


# --- timestamp, bound, uniqueness and configuration-format refusals ----------


def test_review_timestamp_requires_utc_offset_and_normalises_to_utc(
    package: ProtocolPackageV1,
) -> None:
    """Naive review timestamps are refused; offset timestamps normalise to UTC."""

    with pytest.raises(ValidationError, match="requires a UTC offset"):
        review(reviewed_at=datetime(2026, 8, 29, 6, 0))
    with pytest.raises(ValidationError, match="requires a UTC offset"):
        review(reviewed_at="2026-08-29T06:00:00")

    plus_two = datetime(2026, 8, 29, 8, 0, tzinfo=timezone(timedelta(hours=2)))
    normalised = review(reviewed_at=plus_two)
    assert normalised.reviewed_at == REVIEWED_AT
    assert build_offer_digest(offer(package, review=normalised)) == build_offer_digest(
        offer(package)
    )


def test_purchaser_adaptation_refuses_inverted_bounds_and_out_of_range_default() -> None:
    """Buyer controls must declare ordered bounds containing their default value."""

    with pytest.raises(ValidationError, match="must not be below minimum"):
        PurchaserAdaptation(
            adaptation_id=PACKAGE_ADAPTATION,
            label="Level",
            unit_ucum="Pa",
            minimum=0.02,
            maximum=0.01,
            default=0.015,
            step=0.005,
        )
    for bad_default in (-0.005, 0.025):
        with pytest.raises(ValidationError, match="within its own bounds"):
            PurchaserAdaptation(
                adaptation_id=PACKAGE_ADAPTATION,
                label="Level",
                unit_ucum="Pa",
                minimum=0.0,
                maximum=0.02,
                default=bad_default,
                step=0.005,
            )


def test_duplicate_visual_profiles_and_verified_formats_are_refused() -> None:
    """Visual profile lists and delivery-verified format lists reject duplicates."""

    with pytest.raises(ValidationError, match="visual profiles must be unique"):
        visual(profiles=("cymatics.chladni", "cymatics.chladni"))
    with pytest.raises(ValidationError, match="delivery_verified_formats must be unique"):
        review(delivery_verified_formats=(DeliveryFormat.MP3_320_CBR, DeliveryFormat.MP3_320_CBR))


def test_length_band_refuses_inverted_duration_range() -> None:
    """A priced length band cannot end before its minimum duration."""

    with pytest.raises(ValidationError, match="must not be below minimum"):
        LengthBand(
            sku_id="sku.inverted",
            minimum_minutes=30,
            maximum_minutes=15,
            currency="EUR",
            audio_amount_minor=400,
        )


def test_offer_refuses_duplicate_kinds_formats_adaptations_and_skus(
    package: ProtocolPackageV1,
) -> None:
    """Offer declarations reject duplicate kinds, formats, controls and band SKUs."""

    with pytest.raises(ValidationError, match="media kinds must be unique"):
        offer(package, media_kinds=(MediaKind.AUDIO_ONLY, MediaKind.AUDIO_ONLY))
    with pytest.raises(ValidationError, match="formats must be unique"):
        offer(package, formats=(DeliveryFormat.MP3_320_CBR, DeliveryFormat.MP3_320_CBR))

    control = PurchaserAdaptation(
        adaptation_id=PACKAGE_ADAPTATION,
        label="Level",
        unit_ucum="Pa",
        minimum=0.0,
        maximum=0.02,
        default=0.01,
        step=0.005,
    )
    with pytest.raises(ValidationError, match="purchaser adaptations must be unique"):
        offer(package, purchaser_adaptations=(control, control))

    with pytest.raises(ValidationError, match="length band SKUs must be unique"):
        offer(
            package,
            length_bands=(
                LengthBand(
                    sku_id="sku.shared",
                    minimum_minutes=10,
                    maximum_minutes=20,
                    currency="EUR",
                    audio_amount_minor=400,
                ),
                LengthBand(
                    sku_id="sku.shared",
                    minimum_minutes=25,
                    maximum_minutes=60,
                    currency="EUR",
                    audio_amount_minor=900,
                ),
            ),
        )


def test_configuration_refuses_duplicate_formats_and_duplicate_or_unsorted_settings(
    package: ProtocolPackageV1,
) -> None:
    """Buyer configurations require unique formats and canonical, unique settings."""

    built = offer(package)
    with pytest.raises(ValidationError, match="formats must be unique"):
        configuration(built, formats=(DeliveryFormat.MP3_320_CBR, DeliveryFormat.MP3_320_CBR))

    first = AdaptationProposal(
        adaptation_id="audio.carrier.hz",
        value=200.0,
        source=ProposalSource.PURCHASER,
    )
    second = AdaptationProposal(
        adaptation_id=PACKAGE_ADAPTATION,
        value=0.015,
        source=ProposalSource.PURCHASER,
    )
    with pytest.raises(ValidationError, match="name each adaptation once"):
        configuration(built, settings=(second, second))
    with pytest.raises(ValidationError, match="ordered by adaptation identifier"):
        configuration(built, settings=(second, first))


def test_resolving_second_adaptation_and_unexposed_adaptation_on_populated_offer(
    package: ProtocolPackageV1,
) -> None:
    """Configuration lookup scans past non-matching adaptations and refuses absent ones."""

    built = offer(
        package,
        purchaser_adaptations=(
            PurchaserAdaptation(
                adaptation_id="audio.carrier.hz",
                label="Carrier",
                unit_ucum="Hz",
                minimum=180.0,
                maximum=240.0,
                default=200.0,
                step=10.0,
            ),
            PurchaserAdaptation(
                adaptation_id=PACKAGE_ADAPTATION,
                label="Level",
                unit_ucum="Pa",
                minimum=0.0,
                maximum=0.02,
                default=0.01,
                step=0.005,
            ),
        ),
    )
    band, settings = resolve_configuration(built, configuration(built))
    assert band.sku_id == "sku.focus.long"
    assert settings[0].adaptation_id == PACKAGE_ADAPTATION

    missing = configuration(
        built,
        settings=(
            AdaptationProposal(
                adaptation_id="audio.unexposed.control",
                value=1.0,
                source=ProposalSource.PURCHASER,
            ),
        ),
    )
    with pytest.raises(BuildOfferViolation, match="does not expose"):
        resolve_configuration(built, missing)


def test_dual_kind_offer_enforces_video_format_agreement_on_configurations(
    package: ProtocolPackageV1,
) -> None:
    """Video formats require audio-visual pricing, and audio-visual orders require video."""

    dual = offer(
        package,
        media_kinds=(MediaKind.AUDIO_ONLY, MediaKind.AUDIO_VISUAL),
        formats=(DeliveryFormat.MP3_320_CBR, DeliveryFormat.MP4_H264_AAC),
        visual=visual(),
    )
    av_ok = configuration(
        dual,
        media_kind=MediaKind.AUDIO_VISUAL,
        formats=(DeliveryFormat.MP3_320_CBR, DeliveryFormat.MP4_H264_AAC),
    )
    band, _ = resolve_configuration(dual, av_ok)
    assert band.sku_id == "sku.focus.long"
    assert amount_minor(band, MediaKind.AUDIO_VISUAL) == 1500

    video_on_audio_only = configuration(
        dual,
        media_kind=MediaKind.AUDIO_ONLY,
        formats=(DeliveryFormat.MP3_320_CBR, DeliveryFormat.MP4_H264_AAC),
    )
    with pytest.raises(BuildOfferViolation, match="requires an audio-visual configuration"):
        resolve_configuration(dual, video_on_audio_only)

    audio_only_on_av = configuration(
        dual,
        media_kind=MediaKind.AUDIO_VISUAL,
        formats=(DeliveryFormat.MP3_320_CBR,),
    )
    with pytest.raises(BuildOfferViolation, match="must take a video format"):
        resolve_configuration(dual, audio_only_on_av)
