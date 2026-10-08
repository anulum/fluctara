# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio export encrypted identity qualification
"""Exercise real authenticated encryption and public custody refusals without SQL substitutes."""

import hashlib
from collections.abc import Iterator

import pytest

from fluctara.audio.generator_streams import binaural_stream
from fluctara.contracts.programme_passport import BuildOutput
from fluctara.contracts.studio_export import (
    ExportMasteringObservation,
    ExportRendererIdentity,
    ExportSettings,
    StudioExportManifest,
    StudioExportReceipt,
    studio_export_manifest_digest,
)
from fluctara.contracts.studio_project import StudioProjectContent, portable_studio_document
from fluctara.db.field_seal import PHISealCorruption, PHISealKeyUnset, seal
from fluctara.studio.export_custody import (
    open_export_failure,
    open_export_manifest,
    open_export_receipt,
    seal_export_failure,
    seal_export_manifest,
    seal_export_receipt,
)
from fluctara.studio.validation import normalize_studio_settings

OPERATION = "1" * 32


@pytest.fixture
def private_input(monkeypatch: pytest.MonkeyPatch) -> Iterator[StudioExportManifest]:
    """Create a valid frozen current generator and use a dedicated synthetic encryption key."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-export-custody")
    content = StudioProjectContent.model_validate(
        {
            "title": "Original private render",
            "settings": {
                "generator": "binaural",
                "parameters": {
                    "duration_s": 0.1,
                    "carrier_hz": 220.0,
                    "beat_hz": 10.0,
                    "amplitude": 0.25,
                },
            },
        }
    )
    content = content.model_copy(update={"settings": normalize_studio_settings(content.settings)})
    yield StudioExportManifest(
        project_id="studio-" + "2" * 32,
        revision=1,
        portable=portable_studio_document(content),
        settings=ExportSettings(),
        renderer=ExportRendererIdentity(
            source_sha256="3" * 64,
            dependency_sha256="4" * 64,
            toolchain={"python": "3.12.14"},
        ),
        sample_rate_hz=44100,
        frame_count=4410,
    )


def output_receipt(value: StudioExportManifest) -> StudioExportReceipt:
    """Hash real bounded generator bytes to supply valid prepared-output custody."""
    audio = b"".join(
        binaural_stream(
            carrier_hz=220,
            beat_hz=10,
            amplitude=0.25,
            phase_offset=0,
            duration_s=0.1,
            sample_rate=44100,
            bit_depth=24,
        ).iter_bytes()
    )
    return StudioExportReceipt(
        manifest_sha256=studio_export_manifest_digest(value),
        canonical_pcm_sha256=hashlib.sha256(audio[44:]).hexdigest(),
        artifact=BuildOutput(
            asset_id=OPERATION,
            filename=OPERATION + ".wav",
            artifact_sha256=hashlib.sha256(audio).hexdigest(),
            byte_length=len(audio),
        ),
        media_type="audio/wav",
        sample_rate_hz=44100,
        frame_count=4410,
        master_bit_depth=24,
        codec="pcm_s24le",
        mastering=ExportMasteringObservation(sample_peak=0.25, clipped_samples=0),
    )


def test_manifest_receipt_and_failure_round_trip_bind_exact_operation(
    private_input: StudioExportManifest,
) -> None:
    """Real AES-GCM preserves input/output metadata while keeping raw private text absent."""
    digest = studio_export_manifest_digest(private_input)
    frozen = seal_export_manifest("owner", OPERATION, private_input)
    assert "Original private render" not in frozen
    assert open_export_manifest("owner", OPERATION, digest, frozen) == private_input
    receipt = output_receipt(private_input)
    prepared = seal_export_receipt("owner", OPERATION, receipt)
    assert open_export_receipt("owner", OPERATION, private_input, prepared) == receipt
    failure = seal_export_failure("owner", OPERATION, "Export storage is unavailable")
    assert "Export storage" not in failure
    assert open_export_failure("owner", OPERATION, failure) == "Export storage is unavailable"


@pytest.mark.parametrize("fault", ["owner", "operation", "digest"])
def test_input_cannot_be_replayed_under_another_admission(
    private_input: StudioExportManifest,
    fault: str,
) -> None:
    """A valid encrypted input still refuses when any external ledger binding changes."""
    stored = seal_export_manifest("owner", OPERATION, private_input)
    with pytest.raises(PHISealCorruption, match="admission"):
        open_export_manifest(
            "foreign" if fault == "owner" else "owner",
            "9" * 32 if fault == "operation" else OPERATION,
            "0" * 64 if fault == "digest" else studio_export_manifest_digest(private_input),
            stored,
        )


@pytest.mark.parametrize(
    "fault", ["plaintext", "malformed", "foreign-owner", "foreign-operation", "wrong-manifest"]
)
def test_prepared_receipt_refuses_corruption_and_foreign_identity(
    private_input: StudioExportManifest,
    fault: str,
) -> None:
    """Output provenance cannot escape encryption or be relabelled as another job's result."""
    stored: object = seal_export_receipt("owner", OPERATION, output_receipt(private_input))
    if fault == "plaintext":
        stored = "{}"
    elif fault == "malformed":
        stored = seal("{}")
    altered = private_input
    if fault == "wrong-manifest":
        changed = private_input.model_dump(mode="json")
        changed["settings"]["bit_depth"] = 16
        altered = StudioExportManifest.model_validate(changed)
    with pytest.raises(PHISealCorruption):
        open_export_receipt(
            "foreign" if fault == "foreign-owner" else "owner",
            "9" * 32 if fault == "foreign-operation" else OPERATION,
            altered,
            stored,
        )


@pytest.mark.parametrize("fault", ["plaintext", "malformed", "owner", "operation"])
def test_failure_custody_cannot_mislabel_another_account_or_operation(
    private_input: StudioExportManifest,
    fault: str,
) -> None:
    """Failure reasons have the same authenticated binding as private render input."""
    stored: object = seal_export_failure("owner", OPERATION, "Export failed")
    if fault == "plaintext":
        stored = "Export failed"
    elif fault == "malformed":
        stored = seal("{}")
    with pytest.raises(PHISealCorruption):
        open_export_failure(
            "foreign" if fault == "owner" else "owner",
            "9" * 32 if fault == "operation" else OPERATION,
            stored,
        )


def test_missing_key_never_falls_back_to_plaintext(
    private_input: StudioExportManifest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lost-key reads and new writes refuse without replacing encrypted custody."""
    frozen = seal_export_manifest("owner", OPERATION, private_input)
    receipt = output_receipt(private_input)
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    with pytest.raises(PHISealKeyUnset):
        open_export_manifest(
            "owner", OPERATION, studio_export_manifest_digest(private_input), frozen
        )
    with pytest.raises(PHISealKeyUnset):
        seal_export_manifest("owner", OPERATION, private_input)
    with pytest.raises(PHISealKeyUnset):
        seal_export_receipt("owner", OPERATION, receipt)
    with pytest.raises(PHISealKeyUnset):
        seal_export_failure("owner", OPERATION, "Export failed")
