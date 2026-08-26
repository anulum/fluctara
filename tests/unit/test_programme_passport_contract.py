# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Passport Contract Tests
"""Cross-runtime fixture and fail-closed programme-passport tests."""

from __future__ import annotations

import base64
import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]
from pydantic import ValidationError

from fluctara.contracts.programme_passport import (
    REQUIRED_BUILD_GATE_IDS,
    BuildGateResult,
    BuildGateStatus,
    BuildOutput,
    ClaimStateReference,
    ProgrammeBuildAsset,
    ProgrammeBuildManifestV1,
    ProgrammePassportPublicV1,
    ProgrammePassportV1,
    ReproducibilityReceipt,
    canonical_programme_build_json,
    programme_build_manifest_digest,
    programme_passport_digest,
    project_public_passport,
    public_projection_digest,
    reproducibility_receipt_digest,
    seal_programme_build_manifest,
    seal_programme_passport,
    seal_reproducibility_receipt,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "programme_passport_v1_examples.json"
SCHEMA = Path(__file__).parents[2] / "schemas" / "fluctara.programme-passport.v1.schema.json"


def _sha(character: str) -> str:
    return character * 64


def _asset(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "asset_id": "asset.document",
        "role": "document",
        "filename": "docs/readme.pdf",
        "media_type": "application/pdf",
        "artifact_sha256": _sha("a"),
        "byte_length": 10,
        "delivery_class": "exact_download",
        "source_asset_ids": [],
        "rights_ids": ["rights.worldwide"],
        "codec": None,
        "container": None,
        "sample_rate_hz": None,
        "bit_depth": None,
        "frame_count": None,
        "duration_ns": None,
        "channel_order": [],
        "pixel_width": None,
        "pixel_height": None,
        "frame_rate_numerator": None,
        "frame_rate_denominator": None,
        "publication_targets": [],
        "visual_intent": "none",
        "visual_dose_receipt_sha256": None,
        "static_alternative_asset_id": None,
        "cymatics_source_class": None,
        "spoken_content": False,
        "caption_asset_id": None,
        "transcript_asset_id": None,
        "release_id": None,
    }
    body.update(changes)
    return body


def _fixture_payload() -> dict[str, Any]:
    assets = [
        _asset(
            asset_id="asset.caption",
            role="captions",
            filename="media/preview.en.vtt",
            media_type="text/vtt",
            artifact_sha256=_sha("1"),
            byte_length=128,
        ),
        _asset(
            asset_id="asset.cymatics",
            role="cymatics_video",
            filename="media/cymatics.mp4",
            media_type="video/mp4",
            artifact_sha256=_sha("2"),
            byte_length=4096,
            delivery_class="platform_transcoded_preview",
            source_asset_ids=["asset.master"],
            codec="h264",
            container="mp4",
            duration_ns=2_000_000_000,
            pixel_width=1920,
            pixel_height=1080,
            frame_rate_numerator=30,
            frame_rate_denominator=1,
            publication_targets=["youtube"],
            visual_intent="cymatics_demonstration",
            cymatics_source_class="simulated",
        ),
        _asset(
            asset_id="asset.master",
            role="commercial_audio",
            filename="media/master.wav",
            media_type="audio/wav",
            artifact_sha256=_sha("3"),
            byte_length=96_044,
            source_asset_ids=["asset.source"],
            codec="pcm_s24le",
            container="wav",
            sample_rate_hz=48_000,
            bit_depth=24,
            frame_count=16_000,
            duration_ns=1_000_000_000,
            channel_order=["left", "right"],
            release_id="release.demo.1",
        ),
        _asset(
            asset_id="asset.source",
            role="source_material",
            filename="source/source.bin",
            media_type="application/octet-stream",
            artifact_sha256=_sha("4"),
            byte_length=256,
            delivery_class="internal_evidence",
        ),
        _asset(
            asset_id="asset.static",
            role="artwork",
            filename="media/visual-static.png",
            media_type="image/png",
            artifact_sha256=_sha("5"),
            byte_length=2048,
        ),
        _asset(
            asset_id="asset.transcript",
            role="transcript",
            filename="media/preview.en.txt",
            media_type="text/plain",
            artifact_sha256=_sha("6"),
            byte_length=256,
        ),
        _asset(
            asset_id="asset.visual",
            role="preview_video",
            filename="media/visual-stimulus.mp4",
            media_type="video/mp4",
            artifact_sha256=_sha("7"),
            byte_length=8192,
            delivery_class="platform_transcoded_preview",
            source_asset_ids=["asset.master"],
            codec="h264",
            container="mp4",
            duration_ns=1_000_000_000,
            pixel_width=1920,
            pixel_height=1080,
            frame_rate_numerator=60,
            frame_rate_denominator=1,
            publication_targets=["youtube"],
            visual_intent="rhythmic_visual_stimulus",
            visual_dose_receipt_sha256=_sha("8"),
            static_alternative_asset_id="asset.static",
            spoken_content=True,
            caption_asset_id="asset.caption",
            transcript_asset_id="asset.transcript",
        ),
    ]
    passport = seal_programme_passport(
        {
            "passport_id": "passport.demo.1",
            "programme_id": "programme.demo",
            "programme_version": "1.0.0",
            "catalogue_content_sha256": _sha("9"),
            "lifecycle": "active",
            "supersedes_passport_sha256": None,
            "reproducibility_mode": "deterministic_rebuild",
            "nondeterminism_reason": None,
            "protocol": {
                "package_id": "package.demo",
                "package_version": "1.0.0",
                "package_sha256": _sha("a"),
                "compilation_inputs_sha256": _sha("b"),
                "ir_sha256": _sha("c"),
            },
            "recipe": {
                "builder_id": "fluctara.programme-builder",
                "builder_version": "1.0.0",
                "repository_commit": "d" * 40,
                "repository_tree": "e" * 40,
                "dependency_lock_sha256": _sha("f"),
                "environment_sha256": _sha("0"),
                "configuration_sha256": _sha("1"),
                "seeds": [{"seed_id": "seed.audio", "algorithm": "pcg64", "value": 42}],
                "calibrations": [
                    {
                        "calibration_id": "cal.reference",
                        "quantity_id": "digital_full_scale",
                        "unit_ucum": "1",
                        "authority": "reference_fixture",
                        "evidence_sha256": _sha("2"),
                    }
                ],
            },
            "sources": [
                {
                    "source_id": "source.demo",
                    "asset_id": "asset.source",
                    "source_class": "procedural_synthetic",
                    "provenance_sha256": _sha("3"),
                    "licence_evidence_sha256": _sha("4"),
                    "retained": False,
                }
            ],
            "mastering_plan_sha256": _sha("5"),
            "quality_profile_sha256": _sha("6"),
            "release_policy_sha256": _sha("7"),
            "assets": assets,
            "claim_states": [
                {
                    "claim_id": "claim.technical",
                    "status": "supported",
                    "evidence_graph_id": "graph.demo",
                    "evidence_graph_revision": 1,
                    "evidence_graph_sha256": _sha("8"),
                    "claim_object_sha256": _sha("9"),
                    "expires_at": "2027-08-26T00:00:00Z",
                }
            ],
            "qualifications": [
                {
                    "qualification_id": "qualification.demo",
                    "version": 1,
                    "status": "qualified",
                    "claim_sha256": _sha("a"),
                    "expires_at": "2027-08-26T00:00:00Z",
                    "limitations": ["reference fixture only"],
                }
            ],
            "rights": [
                {
                    "rights_id": "rights.worldwide",
                    "status": "concluded_commercial_use",
                    "evidence_sha256": _sha("b"),
                    "territories": ["CH", "EU"],
                    "customer_use_policy_sha256": _sha("c"),
                    "expires_at": None,
                }
            ],
            "safety_evidence": [
                {
                    "policy_id": "multimodal-safety-policy",
                    "policy_version": "2026-07-30",
                    "evidence_sha256": _sha("d"),
                    "rule_ids": ["SAFE-CMP-001", "SAFE-CMP-008"],
                }
            ],
            "accessibility_statement_sha256": _sha("e"),
            "support_policy_sha256": _sha("f"),
            "rollback_policy_sha256": _sha("0"),
            "limitations": ["platform streams are transcoded and not calibrated delivery"],
        }
    )
    outputs = tuple(
        BuildOutput(
            asset_id=item.asset_id,
            filename=item.filename,
            artifact_sha256=item.artifact_sha256,
            byte_length=item.byte_length,
        )
        for item in passport.assets
    )
    reproducibility = seal_reproducibility_receipt(
        {
            "mode": "deterministic_rebuild",
            "primary_inventory_sha256": _sha("1"),
            "confirmation_inventory_sha256": _sha("1"),
            "retained_source_ids": [],
        }
    )
    public = project_public_passport(passport)
    manifest = seal_programme_build_manifest(
        {
            "build_id": "build.demo.1",
            "built_at": "2026-08-26T00:00:00Z",
            "passport": passport,
            "outputs": outputs,
            "reproducibility": reproducibility,
            "release_evidence": [
                {
                    "asset_id": "asset.master",
                    "release_id": "release.demo.1",
                    "passport_sha256": passport.passport_sha256,
                    "receipt_filename": "release-evidence/asset.master.json",
                    "release_receipt_sha256": _sha("3"),
                }
            ],
            "gate_results": [
                BuildGateResult(
                    gate_id=gate,
                    status=BuildGateStatus.PASS,
                    evidence_sha256=_sha("2"),
                )
                for gate in REQUIRED_BUILD_GATE_IDS
            ],
            "public_projection": public,
            "previous_build_manifest_sha256": None,
        }
    )
    return {
        "passport": passport.model_dump(mode="json", by_alias=True),
        "reproducibility": reproducibility.model_dump(mode="json", by_alias=True),
        "public_projection": public.model_dump(mode="json", by_alias=True),
        "manifest": manifest.model_dump(mode="json", by_alias=True),
    }


def test_static_schema_is_draft_2020_12_and_accepts_all_shared_records() -> None:
    schema = json.loads(SCHEMA.read_text())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    for record in json.loads(FIXTURE.read_text()).values():
        validator.validate(record)


def test_shared_fixture_is_exact_and_all_digests_verify() -> None:
    expected = _fixture_payload()
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture == expected
    passport = ProgrammePassportV1.model_validate(fixture["passport"])
    receipt = ReproducibilityReceipt.model_validate(fixture["reproducibility"])
    public = ProgrammePassportPublicV1.model_validate(fixture["public_projection"])
    manifest = ProgrammeBuildManifestV1.model_validate(fixture["manifest"])
    assert programme_passport_digest(passport) == passport.passport_sha256
    assert reproducibility_receipt_digest(receipt) == receipt.receipt_sha256
    assert public_projection_digest(public) == public.public_projection_sha256
    assert programme_build_manifest_digest(manifest) == manifest.build_manifest_sha256
    assert project_public_passport(passport) == public
    assert canonical_programme_build_json(manifest) == json.dumps(
        fixture["manifest"], sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"filename": "../escape"}, "safe relative"),
        ({"role": "commercial_audio"}, "audio assets require"),
        ({"role": "preview_video", "visual_intent": "none"}, "video assets require"),
        ({"publication_targets": ["youtube"]}, "YouTube targets require"),
        (
            {
                "role": "preview_audio",
                "release_id": "release.bad",
                "codec": "pcm_s16le",
                "container": "wav",
                "sample_rate_hz": 48_000,
                "frame_count": 48_000,
                "duration_ns": 1_000_000_000,
                "channel_order": ["mono"],
            },
            "reserved for commercial audio",
        ),
        (
            {
                "role": "preview_video",
                "visual_intent": "rhythmic_visual_stimulus",
                "codec": "h264",
                "container": "mp4",
                "duration_ns": 1_000_000_000,
                "pixel_width": 1920,
                "pixel_height": 1080,
                "frame_rate_numerator": 60,
                "frame_rate_denominator": 1,
            },
            "requires dose evidence",
        ),
        ({"visual_dose_receipt_sha256": _sha("1")}, "reserved for rhythmic"),
        (
            {
                "role": "cymatics_video",
                "visual_intent": "cymatics_demonstration",
                "codec": "h264",
                "container": "mp4",
                "duration_ns": 1_000_000_000,
                "pixel_width": 1920,
                "pixel_height": 1080,
                "frame_rate_numerator": 30,
                "frame_rate_denominator": 1,
            },
            "source class",
        ),
        ({"cymatics_source_class": "simulated"}, "reserved for cymatics"),
        ({"spoken_content": True}, "requires captions"),
        ({"caption_asset_id": "asset.caption"}, "require spoken_content"),
    ],
)
def test_asset_semantic_failures(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ProgrammeBuildAsset.model_validate(_asset(**changes))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {
                "role": "preview_audio",
                "codec": "pcm_s24le",
                "container": "wav",
                "sample_rate_hz": 48_000,
                "frame_count": 100,
                "duration_ns": 1_000,
            },
            "explicit channel_order",
        ),
        (
            {
                "role": "preview_video",
                "codec": "h264",
                "container": "mp4",
                "duration_ns": 1_000,
                "pixel_width": 100,
                "pixel_height": 100,
                "frame_rate_numerator": 30,
                "frame_rate_denominator": 1,
            },
            "explicit visual_intent",
        ),
        ({"visual_intent": "explanatory_visualisation"}, "only valid for video"),
        (
            {
                "role": "commercial_audio",
                "delivery_class": "internal_evidence",
                "codec": "pcm_s24le",
                "container": "wav",
                "sample_rate_hz": 48_000,
                "frame_count": 100,
                "duration_ns": 1_000,
                "channel_order": ["left", "right"],
                "release_id": "release.test",
            },
            "exact-download release_id",
        ),
        ({"channel_order": ["left", "left"]}, "channel_order values must be unique"),
    ],
)
def test_asset_deeper_media_boundaries(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ProgrammeBuildAsset.model_validate(_asset(**changes))


def _validate_resealed_passport(body: dict[str, Any]) -> ProgrammePassportV1:
    body["passport_sha256"] = programme_passport_digest(body)
    return ProgrammePassportV1.model_validate(body)


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("deterministic_reason", "cannot declare nondeterminism"),
        ("retained_without_reason", "require a reason and retained bytes"),
        ("duplicate_asset", "asset_id values must be unique"),
        ("unordered_assets", "assets must be ascending"),
        ("missing_source_asset", "source record must resolve"),
        ("missing_lineage", "asset source lineage must resolve"),
        ("wrong_accessibility_role", "accessibility link has the wrong asset role"),
        ("restricted_commercial_rights", "concluded commercial-use rights"),
    ],
)
def test_passport_semantic_boundaries(mutation: str, message: str) -> None:
    body = copy.deepcopy(_fixture_payload()["passport"])
    if mutation == "deterministic_reason":
        body["nondeterminism_reason"] = "not_allowed"
    elif mutation == "retained_without_reason":
        body["reproducibility_mode"] = "retained_nondeterministic_source"
    elif mutation == "duplicate_asset":
        body["assets"].append(copy.deepcopy(body["assets"][0]))
    elif mutation == "unordered_assets":
        body["assets"][0], body["assets"][1] = body["assets"][1], body["assets"][0]
    elif mutation == "missing_source_asset":
        body["sources"][0]["asset_id"] = "asset.missing"
    elif mutation == "missing_lineage":
        body["assets"][2]["source_asset_ids"] = ["asset.missing"]
    elif mutation == "wrong_accessibility_role":
        body["assets"][4]["static_alternative_asset_id"] = "asset.caption"
    else:
        body["rights"][0]["status"] = "restricted"
    with pytest.raises(ValidationError, match=message):
        _validate_resealed_passport(body)


def test_ordering_text_and_time_validators_fail_closed() -> None:
    fixture = _fixture_payload()["passport"]
    body = copy.deepcopy(fixture)
    body["recipe"]["seeds"] = [
        {"seed_id": "seed.same", "algorithm": "pcg64", "value": 1},
        {"seed_id": "seed.same", "algorithm": "pcg64", "value": 2},
    ]
    with pytest.raises(ValidationError, match="seed_id values must be unique"):
        _validate_resealed_passport(body)

    body = copy.deepcopy(fixture)
    calibration = copy.deepcopy(body["recipe"]["calibrations"][0])
    calibration["calibration_id"] = "cal.z"
    body["recipe"]["calibrations"] = [calibration, body["recipe"]["calibrations"][0]]
    with pytest.raises(ValidationError, match="calibrations must be unique and ascending"):
        _validate_resealed_passport(body)

    body = copy.deepcopy(fixture)
    body["recipe"]["calibrations"] = [
        copy.deepcopy(body["recipe"]["calibrations"][0]),
        copy.deepcopy(body["recipe"]["calibrations"][0]),
    ]
    with pytest.raises(ValidationError, match="calibration_id values must be unique"):
        _validate_resealed_passport(body)

    body = copy.deepcopy(fixture)
    body["limitations"] = [" "]
    with pytest.raises(ValidationError, match="limitations must contain"):
        _validate_resealed_passport(body)

    body = copy.deepcopy(fixture)
    body["claim_states"][0]["expires_at"] = "2027-01-01T00:00:00"
    with pytest.raises(ValidationError, match="must include a UTC offset"):
        _validate_resealed_passport(body)

    body = copy.deepcopy(fixture)
    body["qualifications"][0]["limitations"] = [" "]
    with pytest.raises(ValidationError, match="limitations must contain"):
        _validate_resealed_passport(body)

    asset = _asset(rights_ids=["rights.worldwide", "rights.worldwide"])
    with pytest.raises(ValidationError, match="must be unique and ascending"):
        ProgrammeBuildAsset.model_validate(asset)


def test_claim_state_authority_boundaries_fail_closed() -> None:
    base: dict[str, Any] = {
        "claim_id": "claim.product",
        "status": "supported",
        "evidence_graph_id": "graph.product",
        "evidence_graph_revision": 1,
        "evidence_graph_sha256": _sha("1"),
        "claim_object_sha256": _sha("2"),
        "expires_at": "2027-08-26T00:00:00Z",
    }
    assert ClaimStateReference.model_validate(base).intended_use.value == "evidence_statement"

    partial = copy.deepcopy(base)
    partial["claim_lifecycle_revision"] = 1
    with pytest.raises(ValidationError, match="complete or absent"):
        ClaimStateReference.model_validate(partial)

    health = copy.deepcopy(base)
    health["intended_use"] = "health_recommendation"
    with pytest.raises(ValidationError, match="outside current intended use"):
        ClaimStateReference.model_validate(health)

    unsupported_product = copy.deepcopy(base)
    unsupported_product["intended_use"] = "product_claim"
    with pytest.raises(ValidationError, match="product-supported lifecycle receipt"):
        ClaimStateReference.model_validate(unsupported_product)

    supported_product = copy.deepcopy(unsupported_product)
    supported_product.update(
        {
            "status": "product_supported",
            "claim_lifecycle_revision": 6,
            "claim_lifecycle_sha256": f"sha256:{_sha('3')}",
            "claim_lifecycle_mac": _sha("4"),
        }
    )
    assert ClaimStateReference.model_validate(supported_product).claim_lifecycle_revision == 6


def test_superseded_passport_and_detached_signature_binding() -> None:
    body = copy.deepcopy(_fixture_payload()["passport"])
    body["lifecycle"] = "superseded"
    body["supersedes_passport_sha256"] = _sha("9")
    assert _validate_resealed_passport(body).lifecycle.value == "superseded"

    private_key = Ed25519PrivateKey.generate()
    signed_digest = _sha("0")
    signature = private_key.sign(bytes.fromhex(signed_digest))
    detached = {
        "algorithm": "ed25519",
        "key_id": "key.coverage",
        "public_key_b64": base64.b64encode(
            private_key.public_key().public_bytes(
                serialization.Encoding.Raw,
                serialization.PublicFormat.Raw,
            )
        ).decode(),
        "signature_b64": base64.b64encode(signature).decode(),
        "signed_sha256": signed_digest,
    }
    body = copy.deepcopy(_fixture_payload()["passport"])
    body["signature"] = detached
    body["passport_sha256"] = programme_passport_digest(body)
    with pytest.raises(ValidationError, match="signature must bind passport_sha256"):
        ProgrammePassportV1.model_validate(body)

    manifest = copy.deepcopy(_fixture_payload()["manifest"])
    manifest["signature"] = detached
    manifest["build_manifest_sha256"] = programme_build_manifest_digest(manifest)
    with pytest.raises(ValidationError, match="signature must bind build_manifest_sha256"):
        ProgrammeBuildManifestV1.model_validate(manifest)


def test_passport_rejects_tamper_and_invalid_cross_references() -> None:
    fixture = _fixture_payload()
    for mutation, message in (
        (("passport_sha256", _sha("0")), "does not authenticate"),
        (("lifecycle", "superseded"), "requires exact predecessor"),
        (("supersedes_passport_sha256", _sha("1")), "requires superseded lifecycle"),
    ):
        body = copy.deepcopy(fixture["passport"])
        body[mutation[0]] = mutation[1]
        with pytest.raises(ValidationError, match=message):
            ProgrammePassportV1.model_validate(body)

    body = copy.deepcopy(fixture["passport"])
    body["assets"][0]["rights_ids"] = ["rights.missing"]
    body["passport_sha256"] = programme_passport_digest(body)
    with pytest.raises(ValidationError, match="rights references must resolve"):
        ProgrammePassportV1.model_validate(body)


def test_retained_source_mode_and_recipe_ordering() -> None:
    body = copy.deepcopy(_fixture_payload()["passport"])
    body.pop("passport_sha256")
    body["reproducibility_mode"] = "retained_nondeterministic_source"
    body["nondeterminism_reason"] = "licensed_field_recording"
    body["sources"][0]["retained"] = True
    passport = seal_programme_passport(body)
    assert passport.sources[0].retained is True

    body = copy.deepcopy(body)
    body["recipe"]["seeds"] = [
        {"seed_id": "seed.z", "algorithm": "pcg64", "value": 2},
        {"seed_id": "seed.a", "algorithm": "pcg64", "value": 1},
    ]
    with pytest.raises(ValidationError, match="ascending by seed_id"):
        seal_programme_passport(body)


def test_receipt_gate_and_manifest_failures() -> None:
    fixture = _fixture_payload()
    retained = {
        "mode": "retained_nondeterministic_source",
        "primary_inventory_sha256": _sha("1"),
        "confirmation_inventory_sha256": None,
        "retained_source_ids": ["source.demo"],
    }
    assert seal_reproducibility_receipt(retained).retained_source_ids == ("source.demo",)
    with pytest.raises(ValidationError, match="identical dual inventories"):
        seal_reproducibility_receipt(
            {
                "mode": "deterministic_rebuild",
                "primary_inventory_sha256": _sha("1"),
                "confirmation_inventory_sha256": _sha("2"),
                "retained_source_ids": [],
            }
        )
    with pytest.raises(ValidationError, match="require evidence only"):
        BuildGateResult(gate_id="PAS-001", status=BuildGateStatus.PASS)
    with pytest.raises(ValidationError, match="require a reason_code"):
        BuildGateResult(gate_id="PAS-001", status=BuildGateStatus.BLOCKED)
    assert (
        BuildGateResult(
            gate_id="PAS-001",
            status=BuildGateStatus.FAIL,
            reason_code="review_failed",
        ).reason_code
        == "review_failed"
    )

    body = copy.deepcopy(fixture["manifest"])
    body["gate_results"] = body["gate_results"][1:]
    body["build_manifest_sha256"] = programme_build_manifest_digest(body)
    with pytest.raises(ValidationError, match="required build gates must pass"):
        ProgrammeBuildManifestV1.model_validate(body)


def _validate_resealed_manifest(body: dict[str, Any]) -> ProgrammeBuildManifestV1:
    body["build_manifest_sha256"] = programme_build_manifest_digest(body)
    return ProgrammeBuildManifestV1.model_validate(body)


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("unordered_outputs", "outputs must be unique and ascending"),
        ("duplicate_output", "output asset IDs must be unique"),
        ("missing_output", "cover every passport asset exactly"),
        ("output_metadata", "output metadata does not match"),
        ("duplicate_release", "release evidence asset IDs must be unique"),
        ("missing_release", "requires exactly one release receipt"),
        ("release_link", "does not bind passport and asset"),
        ("duplicate_gate", "gate IDs must be unique"),
        ("reproducibility_mode", "mode does not match passport"),
        ("public_projection", "must be derived from the passport"),
        ("authority", "authority boundary does not match"),
    ],
)
def test_manifest_semantic_boundaries(mutation: str, message: str) -> None:
    body = copy.deepcopy(_fixture_payload()["manifest"])
    if mutation == "unordered_outputs":
        body["outputs"][0], body["outputs"][1] = body["outputs"][1], body["outputs"][0]
    elif mutation == "duplicate_output":
        body["outputs"][1] = copy.deepcopy(body["outputs"][0])
    elif mutation == "missing_output":
        body["outputs"] = body["outputs"][:-1]
    elif mutation == "output_metadata":
        body["outputs"][0]["byte_length"] += 1
    elif mutation == "duplicate_release":
        body["release_evidence"].append(copy.deepcopy(body["release_evidence"][0]))
    elif mutation == "missing_release":
        body["release_evidence"] = []
    elif mutation == "release_link":
        body["release_evidence"][0]["release_id"] = "release.wrong"
    elif mutation == "duplicate_gate":
        body["gate_results"].append(copy.deepcopy(body["gate_results"][0]))
    elif mutation == "reproducibility_mode":
        body["reproducibility"] = seal_reproducibility_receipt(
            {
                "mode": "retained_nondeterministic_source",
                "primary_inventory_sha256": _sha("1"),
                "confirmation_inventory_sha256": None,
                "retained_source_ids": ["source.demo"],
            }
        ).model_dump(mode="json", by_alias=True)
    elif mutation == "public_projection":
        projection = body["public_projection"]
        projection["programme_version"] = "2.0.0"
        projection["public_projection_sha256"] = public_projection_digest(projection)
    else:
        body["authority"] = "unauthorized"
    with pytest.raises(ValidationError, match=message):
        _validate_resealed_manifest(body)


def test_reproducibility_and_manifest_digests_reject_tamper() -> None:
    fixture = _fixture_payload()
    receipt = copy.deepcopy(fixture["reproducibility"])
    receipt["receipt_sha256"] = _sha("0")
    with pytest.raises(ValidationError, match="receipt digest mismatch"):
        ReproducibilityReceipt.model_validate(receipt)

    retained = {
        "mode": "retained_nondeterministic_source",
        "primary_inventory_sha256": _sha("1"),
        "confirmation_inventory_sha256": _sha("1"),
        "retained_source_ids": ["source.demo"],
    }
    with pytest.raises(ValidationError, match="source IDs and no confirmation"):
        seal_reproducibility_receipt(retained)

    manifest = copy.deepcopy(fixture["manifest"])
    manifest["build_manifest_sha256"] = _sha("0")
    with pytest.raises(ValidationError, match="does not authenticate the manifest"):
        ProgrammeBuildManifestV1.model_validate(manifest)

    public = copy.deepcopy(fixture["public_projection"])
    public["public_projection_sha256"] = _sha("0")
    with pytest.raises(ValidationError, match="public projection digest mismatch"):
        ProgrammePassportPublicV1.model_validate(public)

    assert len(programme_passport_digest({"recorded_at": datetime(2026, 8, 26, tzinfo=UTC)})) == 64


def test_unknown_fields_and_unsupported_canonical_values_fail() -> None:
    body = copy.deepcopy(_fixture_payload()["passport"])
    body["unknown"] = True
    with pytest.raises(ValidationError, match="extra_forbidden"):
        ProgrammePassportV1.model_validate(body)
    with pytest.raises(TypeError, match="unsupported canonical"):
        programme_passport_digest({"invalid": object()})
