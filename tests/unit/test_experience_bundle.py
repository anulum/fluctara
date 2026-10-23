# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Owned completed export to portable experience delivery
"""Exercise public response lifetime and genuine private temporary file custody."""

import hashlib
import time
from contextlib import ExitStack
from functools import partial
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.audio.zip_stream import ArchiveEntry, StoredZipStream
from fluctara.billing.resource_ledger import ResourceConflict
from fluctara.billing.resource_results import result_identity
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.contracts.experience_bundle import (
    ExperienceWorkspaceReference,
    ExportExperienceBundle,
)
from fluctara.contracts.programme_passport import BuildOutput
from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings
from fluctara.contracts.studio_export import StudioExportManifest, StudioExportReceipt
from fluctara.db.field_seal import PHISealCorruption
from fluctara.studio.experience_archive import read_experience_archive
from fluctara.studio.experience_bundle import (
    ExperienceDeadlineExceeded,
    ExperienceDelivery,
    ExperienceDownloadDenied,
    experience_spool,
    prepare_experience_export,
)
from fluctara.studio.experience_identity import ExperienceIdentityUnavailable
from fluctara.studio.export_audiovisual_package import ASSET_FILES
from fluctara.studio.export_download import studio_download_access
from fluctara.studio.export_lifecycle import StudioExportStores
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.workspaces.references import discover_reference
from tests.integration.test_studio_export_store import (
    ExportStores,
    intent,
    manifest,
    rendered_receipt,
)
from tests.integration.test_studio_export_store import stores as stores
from tests.unit.test_experience_archive import file_bytes
from tests.unit.test_experience_identity import configured_identity


def retained_original(
    stores: ExportStores,
    raw: bytes | None = None,
    *,
    wrong_media: bool = False,
    owner: str = "owner",
) -> str:
    """Publish actual generator bytes or an opaque AV ZIP profile through original custody.

    AV role payloads here qualify packaging and corruption refusal only. Real
    codec/PCM qualification belongs to the native API integration matrix.
    """
    value = manifest()
    if raw is not None:
        value = StudioExportManifest.model_validate(
            {
                **value.model_dump(mode="json"),
                "schema_version": "fluctara.studio-audiovisual-export.v1",
                "settings": StudioAudiovisualSettings().model_dump(mode="json"),
                "renderer": {
                    **value.renderer.model_dump(mode="json"),
                    "renderer": "fluctara.studio-audiovisual-renderer.v1",
                },
            }
        )
    operation = stores.ledger.reserve(
        intent(value, owner=owner), now=110, within=stores.jobs.admission(value)
    )
    with resource_worker_guard(stores.path) as guard:
        worker = stores.ledger.start(owner, operation.operation_id, guard_identity=guard)
        assert worker is not None
        audio, original = rendered_receipt(operation.operation_id, value)
        data = audio if raw is None else raw
        receipt = StudioExportReceipt.model_validate(
            {
                **original.model_dump(mode="json"),
                "schema_version": "fluctara.studio-audio-export-receipt.v1"
                if raw is None
                else "fluctara.studio-audiovisual-export-receipt.v1",
                "artifact": BuildOutput(
                    asset_id=operation.operation_id,
                    filename=operation.operation_id + (".wav" if raw is None else ".zip"),
                    artifact_sha256=hashlib.sha256(data).hexdigest(),
                    byte_length=len(data),
                ).model_dump(mode="json"),
                "media_type": "audio/wav" if raw is None else "application/zip",
                "codec": "pcm_24bit" if raw is None else "ffv1-pcm+h264-aac-review-package",
            }
        )
        stores.jobs.prepare_receipt(owner, operation.operation_id, worker, receipt)
        published = stores.results.publish(
            owner,
            operation.operation_id,
            worker,
            data,
            "incorrect/source" if wrong_media else receipt.media_type,
        )
        stores.ledger.finish(
            owner,
            operation.operation_id,
            worker,
            artifact=result_identity(owner, operation.operation_id),
            sha256=published.sha256,
        )
    return operation.operation_id


def original_av_profile(
    *, missing: bool = False, compressed: bool = False, large: bool = False
) -> bytes:
    """Create concrete original ZIP role profiles; these opaque bytes are never codec proof."""
    roles = sorted(ASSET_FILES - ({"master.nut"} if missing else set()))
    data = {name: (b"opaque-role:" + name.encode()) * (70000 if large else 1) for name in roles}
    if compressed:
        source = BytesIO()
        with ZipFile(source, "w", ZIP_DEFLATED) as archive:
            for name, contents in data.items():
                archive.writestr(name, contents)
        return source.getvalue()
    return b"".join(
        StoredZipStream(
            [ArchiveEntry(name, len(data[name]), partial(file_bytes, data[name])) for name in roles]
        ).iter_bytes()
    )


@pytest.mark.parametrize("audiovisual", [False, True])
def test_original_result_repackages_only_bound_media_and_closes_custody(
    stores: ExportStores, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, audiovisual: bool
) -> None:
    """Preserve bound media and exclude delivery context from independently readable files."""
    identity = configured_identity(monkeypatch)
    raw = original_av_profile() if audiovisual else None
    operation = retained_original(stores, raw)
    job = stores.jobs.job("owner", operation)
    assert job.receipt is not None
    ticket = studio_download_access("owner", operation, job.receipt.artifact.artifact_sha256).ticket
    runtime = StudioExportRuntime(billing_path=stores.path, export_root=str(tmp_path / "portable"))
    engine = create_engine("sqlite://")
    try:
        with Session(engine) as db:
            delivery = prepare_experience_export(
                ExportExperienceBundle(operation_id=operation, projection="private"),
                "owner",
                db,
                StudioExportStores(stores.ledger, stores.results, stores.jobs),
                identity,
                runtime,
                ticket,
                merchant_id="",
            )
            complete = b"".join(delivery)
        assert len(complete) == delivery.content_length
        archive = read_experience_archive(BytesIO(complete), identity)
        assert archive.receipt.canonical_pcm_sha256 == job.receipt.canonical_pcm_sha256
        with ZipFile(BytesIO(complete)) as bundle:
            assert not {"delivery.json", "review.txt"} & set(bundle.namelist())
            if raw is not None:
                with ZipFile(BytesIO(raw)) as original:
                    for name in bundle.namelist():
                        if name not in {
                            "manifest.json",
                            "project.json",
                            "receipt.json",
                            "rights.json",
                            "README.txt",
                        }:
                            assert bundle.read(name) == original.read(name)
        assert next(delivery, None) is None
        if audiovisual:
            assert not list((tmp_path / "portable").iterdir())
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "refusal",
    [
        "pending",
        "ticket",
        "teaching-companion",
        "receipt",
        "missing-role",
        "compressed",
        "size",
        "signer",
        "deadline",
    ],
)
def test_original_delivery_refuses_invalid_authority_custody_and_current_budget(
    stores: ExportStores, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
    """Refuse corrupt originals, changed authority, lower storage bounds and elapsed time."""
    identity = configured_identity(monkeypatch)
    av = refusal in {"missing-role", "compressed", "size", "signer"}
    raw = (
        original_av_profile(
            missing=refusal == "missing-role",
            compressed=refusal == "compressed",
            large=refusal == "size",
        )
        if av
        else None
    )
    if refusal == "pending":
        value = manifest()
        operation = stores.ledger.reserve(
            intent(value), now=110, within=stores.jobs.admission(value)
        ).operation_id
    else:
        operation = retained_original(stores, raw, wrong_media=refusal == "receipt")
    job = stores.jobs.job("owner", operation)
    ticket = (
        "invalid"
        if job.receipt is None or refusal == "ticket"
        else studio_download_access("owner", operation, job.receipt.artifact.artifact_sha256).ticket
    )
    runtime = StudioExportRuntime(
        billing_path=stores.path,
        export_root=str(tmp_path / "portable"),
        job_seconds=1 if refusal == "deadline" else 120,
        max_audiovisual_bytes=2**20,
    )
    domain = StudioExportStores(stores.ledger, stores.results, stores.jobs)
    if refusal == "signer":
        monkeypatch.delenv("FLUCTARA_EXPERIENCE_KEY_ID")
        monkeypatch.delenv("FLUCTARA_EXPERIENCE_SIGNING_KEY_B64")
        identity = type(identity).from_environment()
    engine = create_engine("sqlite://")
    errors = {
        "pending": ResourceConflict,
        "ticket": ExperienceDownloadDenied,
        "receipt": PHISealCorruption,
        "signer": ExperienceIdentityUnavailable,
        "deadline": ExperienceDeadlineExceeded,
    }
    try:
        with Session(engine) as db:
            references = (
                ()
                if refusal != "teaching-companion"
                else (
                    ExperienceWorkspaceReference(
                        reference=discover_reference(
                            "soundscape", "procedural-gentle-rain", "1.0.0", "owner", db
                        ).reference
                    ),
                )
            )
            body = ExportExperienceBundle(
                operation_id=operation,
                projection="teaching" if references else "private",
                references=references,
            )
            with pytest.raises(errors.get(refusal, ValueError)):
                delivery = prepare_experience_export(
                    body, "owner", db, domain, identity, runtime, ticket, merchant_id=""
                )
                if refusal == "deadline":
                    time.sleep(1.05)
                b"".join(delivery)
        if (tmp_path / "portable").exists():
            assert not list((tmp_path / "portable").iterdir())
    finally:
        engine.dispose()


def admitted() -> None:
    """Represent an actual caller with no elapsed deadline refusal."""


def test_completed_delivery_closes_real_source_and_stays_closed(tmp_path: Path) -> None:
    """Consume genuine file bytes and observe actual closure on end of response."""
    cleanup = ExitStack()
    source = cleanup.enter_context(experience_spool(str(tmp_path)))
    source.write(b"original output")
    source.seek(0)
    chunks = iter(partial(source.read, 4), b"")
    delivery = ExperienceDelivery(chunks, 15, cleanup, admitted)
    assert iter(delivery) is delivery
    assert b"".join(delivery) == b"original output"
    assert source.closed
    assert next(delivery, None) is None
    delivery.close()
    assert not list(tmp_path.iterdir())


def test_abandoned_delivery_closes_before_and_during_iteration(tmp_path: Path) -> None:
    """Disconnect before output and after one chunk release the same owned file."""
    for begin in (False, True):
        cleanup = ExitStack()
        source = cleanup.enter_context(experience_spool(str(tmp_path)))
        source.write(b"original output")
        source.seek(0)
        delivery = ExperienceDelivery(iter(partial(source.read, 4), b""), 15, cleanup, admitted)
        if begin:
            assert next(delivery) == b"orig"
        delivery.close()
        assert source.closed
        assert next(delivery, None) is None
    assert not list(tmp_path.iterdir())


def test_reader_and_execution_refusals_release_private_custody(tmp_path: Path) -> None:
    """Real file read failure and a caller deadline both free the owned temporary file."""
    cleanup = ExitStack()
    source = cleanup.enter_context(experience_spool(str(tmp_path)))
    source.close()
    delivery = ExperienceDelivery(iter(partial(source.read, 4), b""), 1, cleanup, admitted)
    with pytest.raises(ValueError, match="closed file"):
        next(delivery)
    assert next(delivery, None) is None

    def expired() -> None:
        """Supply the public delivery's supported finite-budget refusal."""
        raise ExperienceDeadlineExceeded("Elapsed original execution deadline")

    cleanup = ExitStack()
    source = cleanup.enter_context(experience_spool(str(tmp_path)))
    delivery = ExperienceDelivery(iter((b"original",)), 8, cleanup, expired)
    with pytest.raises(ExperienceDeadlineExceeded):
        next(delivery)
    assert source.closed
    assert next(delivery, None) is None
    assert not list(tmp_path.iterdir())


def test_spool_refuses_nonexistent_storage_without_fallback(tmp_path: Path) -> None:
    """An unavailable explicitly selected storage root never uses a system temp fallback."""
    with pytest.raises(FileNotFoundError), experience_spool(str(tmp_path / "missing")):
        pytest.fail("Unconfigured storage must refuse")
