# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experience bundle wire contract qualification
"""Check actual portable wire readers, signatures, file bounds and private references.

These metadata tests do not qualify media decoding, issuer trust or live rights;
those remain distinct archive, authority and native integration boundaries.
"""

import base64
import hashlib
import json
from datetime import UTC, datetime
from typing import Literal

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fluctara.contracts.experience_bundle import (
    AUDIOVISUAL_FILES,
    METADATA_FILES,
    BundleFilename,
    BundleProjection,
    ExperienceFile,
    ExperienceManifest,
    ExperiencePurchaseReference,
    ExperienceReceipt,
    ExperienceRights,
    ExportExperienceBundle,
    SignedExperienceManifest,
)
from fluctara.contracts.programme_passport import canonical_programme_build_json


def manifest_payload(media: tuple[BundleFilename, ...] = ("audio.wav",)) -> dict[str, object]:
    """Provide bounded metadata declarations for one supported fixed-role archive."""
    names = sorted((*METADATA_FILES, *media))
    return {
        "projection": "private",
        "issued_at": "2026-10-22T19:00:00Z",
        "project_sha256": "a" * 64,
        "files": [{"file": name, "byte_length": 100, "sha256": "b" * 64} for name in names],
    }


def signed_payload(text: str, projection: BundleProjection = "private") -> dict[str, object]:
    """Sign exact submitted bytes using an explicitly synthetic fixture issuer."""
    digest = hashlib.sha256(text.encode()).hexdigest()
    key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    return {
        "projection": projection,
        "content_json": text,
        "sha256": digest,
        "signature": {
            "algorithm": "ed25519",
            "key_id": "synthetic-experience-issuer",
            "public_key_b64": base64.b64encode(key.public_key().public_bytes_raw()).decode(),
            "signature_b64": base64.b64encode(key.sign(bytes.fromhex(digest))).decode(),
            "signed_sha256": digest,
        },
    }


@pytest.mark.parametrize(
    "media", [("audio.wav",), ("audio.flac",), ("audio.mp3",), tuple(sorted(AUDIOVISUAL_FILES))]
)
def test_supported_media_sets_round_trip_exact_signed_json(
    media: tuple[BundleFilename, ...],
) -> None:
    """Require the real signature reader to bind complete ordered media declarations."""
    manifest = ExperienceManifest.model_validate_json(json.dumps(manifest_payload(media)))
    text = canonical_programme_build_json(manifest)
    envelope = SignedExperienceManifest.model_validate_json(json.dumps(signed_payload(text)))
    assert envelope.manifest() == manifest
    assert SignedExperienceManifest.model_validate_json(envelope.model_dump_json()) == envelope
    assert tuple(file.file for file in manifest.files) == tuple(sorted((*METADATA_FILES, *media)))
    assert manifest.issued_at == datetime(2026, 10, 22, 19, tzinfo=UTC)


def test_manifest_requires_every_role_without_duplicates_or_extra_media() -> None:
    """Refuse missing, repeated, reordered and unsupported combinations before file reads."""
    valid = ExperienceManifest.model_validate_json(json.dumps(manifest_payload()))
    cases = [(), tuple(reversed(valid.files)), (*valid.files, valid.files[-1])]
    for files in cases:
        with pytest.raises(ValueError):
            ExperienceManifest.model_validate(valid.model_dump() | {"files": files})
    with pytest.raises(ValueError, match="roles are incomplete"):
        ExperienceManifest.model_validate_json(
            json.dumps(manifest_payload(("audio.wav", "audio.flac")))
        )
    with pytest.raises(ValueError, match="UTC offset"):
        ExperienceManifest.model_validate_json(
            json.dumps(manifest_payload() | {"issued_at": "2026-10-22T19:00:00"})
        )
    instant = datetime(2026, 10, 22, 19, 0, 0, 123456, tzinfo=UTC)
    with pytest.raises(ValueError, match="UTC offset"):
        ExperienceManifest.model_validate(
            valid.model_dump() | {"issued_at": instant.replace(tzinfo=None)}
        )
    exact = ExperienceManifest.model_validate_json(
        json.dumps(manifest_payload() | {"issued_at": "2026-10-22T21:00:00.123456+02:00"})
    )
    assert exact.issued_at == instant


def test_file_names_and_metadata_and_total_lengths_are_bounded() -> None:
    """Reject traversal and impossible allocations without allocating declared file bodies."""
    with pytest.raises(ValueError):
        ExperienceFile.model_validate(
            {"file": "../audio.wav", "byte_length": 1, "sha256": "a" * 64}
        )
    with pytest.raises(ValueError, match="metadata exceeds"):
        ExperienceFile(file="project.json", byte_length=256 * 2**10 + 1, sha256="a" * 64)
    assert ExperienceFile(file="project.json", byte_length=256 * 2**10, sha256="a" * 64)
    valid = ExperienceManifest.model_validate_json(
        json.dumps(manifest_payload(tuple(sorted(AUDIOVISUAL_FILES))))
    )
    files = tuple(
        ExperienceFile(file=file.file, byte_length=60 * 2**20, sha256=file.sha256)
        if file.file in AUDIOVISUAL_FILES
        else file
        for file in valid.files
    )
    with pytest.raises(ValueError, match="archive byte bound"):
        ExperienceManifest(
            projection="private",
            issued_at=valid.issued_at,
            project_sha256=valid.project_sha256,
            files=files,
        )


@pytest.mark.parametrize(
    "timestamp",
    ["123", "123.5", "2026-10-23", "2026-10-23T00:00:00", "2026-10-23T00:00:00.1234567Z"],
)
def test_timestamp_wire_never_invents_an_offset_or_truncates_precision(timestamp: str) -> None:
    """Refuse epoch shorthand and precision the actual portable datetime cannot retain."""
    with pytest.raises(ValueError):
        ExperienceManifest.model_validate_json(
            json.dumps(manifest_payload() | {"issued_at": timestamp})
        )


def test_signed_manifest_refuses_hash_canonical_projection_and_signature_drift() -> None:
    """Distinguish authentic signatures from a matching canonical payload binding."""
    manifest = ExperienceManifest.model_validate_json(json.dumps(manifest_payload()))
    text = canonical_programme_build_json(manifest)
    valid = SignedExperienceManifest.model_validate_json(json.dumps(signed_payload(text)))
    with pytest.raises(ValueError, match="digest differs"):
        SignedExperienceManifest.model_validate_json(
            json.dumps(signed_payload(text) | {"sha256": "0" * 64})
        )
    with pytest.raises(ValueError, match="not canonical"):
        SignedExperienceManifest.model_validate_json(
            json.dumps(signed_payload(json.dumps(manifest.model_dump(mode="json"), indent=2)))
        )
    with pytest.raises(ValueError, match="signature binding differs"):
        SignedExperienceManifest.model_validate_json(json.dumps(signed_payload(text, "teaching")))
    different = signed_payload(text + " ")
    with pytest.raises(ValueError, match="signature binding differs"):
        SignedExperienceManifest.model_validate_json(
            json.dumps(signed_payload(text) | {"signature": different["signature"]})
        )
    with pytest.raises(ValueError, match="UTF-8 byte bound"):
        SignedExperienceManifest.model_validate_json(json.dumps(signed_payload("é" * 32769)))
    with pytest.raises(ValueError):
        SignedExperienceManifest.model_validate_json(
            valid.model_dump_json().replace("fluctara.experience-bundle.v1", "unknown.v2")
        )


def purchase_reference_payload() -> dict[str, object]:
    """Describe an opaque paid-file reference without any bearer/session credential."""
    return {
        "kind": "purchase",
        "purchase_id": "purchase-original",
        "asset": {
            "asset_id": "asset-original",
            "artifact_sha256": "a" * 64,
            "byte_length": 100,
            "media_type": "audio/flac",
        },
        "media_licence_version": "2026-08-29",
        "expires_at": "2026-10-23T02:00:00+02:00",
    }


def test_purchase_wire_reuses_strict_passport_and_absolute_expiry_without_credentials() -> None:
    """Keep a verified snapshot separate from an access token or permission to copy media."""
    value = ExperiencePurchaseReference.model_validate_json(
        json.dumps(purchase_reference_payload())
    )
    assert value.expires_at == datetime(2026, 10, 23, tzinfo=UTC)
    assert ExperiencePurchaseReference.model_validate(value.model_dump()) == value
    payload = purchase_reference_payload()
    payload["asset"] = {
        "asset_id": "asset-original",
        "artifact_sha256": "a" * 64,
        "byte_length": "100",
        "media_type": "audio/flac",
    }
    with pytest.raises(ValueError):
        ExperiencePurchaseReference.model_validate_json(json.dumps(payload))
    payload["asset"] = {
        "asset_id": "asset-original",
        "artifact_sha256": "a" * 64,
        "byte_length": 2**53,
        "media_type": "audio/flac",
    }
    with pytest.raises(ValueError, match="exact browser integer"):
        ExperiencePurchaseReference.model_validate_json(json.dumps(payload))
    with pytest.raises(ValueError):
        ExperiencePurchaseReference.model_validate_json(
            json.dumps(purchase_reference_payload() | {"session_token": "never portable"})
        )
    with pytest.raises(ValueError, match="UTC offset"):
        ExperiencePurchaseReference.model_validate_json(
            json.dumps(purchase_reference_payload() | {"expires_at": "2026-10-23T00:00:00"})
        )


def test_private_reference_attachments_cannot_leak_into_teaching_or_repeat() -> None:
    """Enforce distinct wire selectors and token-free retained reference snapshots."""
    workspace = {
        "kind": "workspace",
        "reference": {
            "schema_version": "fluctara.workspace-reference.v1",
            "kind": "source",
            "authority": "soundscape",
            "id": "source-original",
            "version": "1",
            "sha256": "b" * 64,
        },
    }
    references = [workspace, purchase_reference_payload()]
    private = ExperienceRights.model_validate_json(
        json.dumps({"projection": "private", "references": references})
    )
    assert len(private.references) == 2
    assert ExperienceRights(projection="teaching").references == ()
    with pytest.raises(ValueError, match="cannot disclose"):
        ExperienceRights.model_validate_json(
            json.dumps({"projection": "teaching", "references": references})
        )
    with pytest.raises(ValueError, match="unique"):
        ExperienceRights.model_validate_json(
            json.dumps({"projection": "private", "references": [workspace, workspace]})
        )
    selected = ExportExperienceBundle.model_validate_json(
        json.dumps(
            {
                "operation_id": "a" * 32,
                "projection": "private",
                "references": [
                    workspace,
                    {
                        "kind": "purchase",
                        "purchase_id": "purchase-original",
                        "asset_id": "asset-original",
                    },
                ],
            }
        )
    )
    assert len(selected.references) == 2


@pytest.mark.parametrize("format_name", ["wav", "flac", "mp3", "audiovisual"])
def test_portable_receipt_binds_real_renderer_family_precision_and_codec(
    format_name: Literal["wav", "flac", "mp3", "audiovisual"],
) -> None:
    """Prevent a receipt from relabelling existing export precision, codec or renderer."""
    codecs = {
        "wav": "pcm_24bit",
        "flac": "flac",
        "mp3": "libmp3lame-320k",
        "audiovisual": "ffv1-pcm+h264-aac-review-package",
    }
    payload: dict[str, object] = {
        "project_sha256": "a" * 64,
        "canonical_pcm_sha256": "b" * 64,
        "sample_rate_hz": 44100,
        "frame_count": 4410,
        "master_bit_depth": 24,
        "settings": {"format": format_name, "bit_depth": 24, "cycles": 1},
        "renderer": {
            "renderer": "fluctara.studio-audiovisual-renderer.v1"
            if format_name == "audiovisual"
            else "fluctara.studio-audio-renderer.v1",
            "source_sha256": "c" * 64,
            "dependency_sha256": "d" * 64,
            "toolchain": {"fixture": "contract-only"},
        },
        "codec": codecs[format_name],
        "mastering": {"sample_peak": 0.2, "clipped_samples": 0},
    }
    receipt = ExperienceReceipt.model_validate_json(json.dumps(payload))
    assert ExperienceReceipt.model_validate_json(receipt.model_dump_json()) == receipt
    with pytest.raises(ValueError, match="PCM sample count"):
        ExperienceReceipt.model_validate_json(
            json.dumps(
                payload
                | {
                    "mastering": {"sample_peak": 1.5, "clipped_samples": 8821},
                }
            )
        )
    for change in ({"master_bit_depth": 16}, {"codec": "pcm_32bit"}):
        with pytest.raises(ValueError, match="differs from settings"):
            ExperienceReceipt.model_validate_json(json.dumps(payload | change))
    with pytest.raises(ValueError):
        ExperienceReceipt.model_validate_json(json.dumps(payload | {"frame_count": "4410"}))
    renderer = receipt.renderer.model_dump()
    renderer["renderer"] = (
        "fluctara.studio-audio-renderer.v1"
        if format_name == "audiovisual"
        else "fluctara.studio-audiovisual-renderer.v1"
    )
    with pytest.raises(ValueError, match="differs from settings"):
        ExperienceReceipt.model_validate_json(json.dumps(payload | {"renderer": renderer}))


@pytest.mark.parametrize("timestamp", ["0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"])
def test_absolute_time_refuses_utc_calendar_overflow_as_a_wire_error(timestamp: str) -> None:
    """Refuse untrusted UTC calendar overflow as a wire validation error."""
    payload = manifest_payload() | {"issued_at": timestamp}
    with pytest.raises(ValueError):
        ExperienceManifest.model_validate_json(json.dumps(payload))
