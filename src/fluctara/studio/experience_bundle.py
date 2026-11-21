# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Owned completed export to portable experience delivery
"""Repackage retained original output without rerendering or exporting paid assets."""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from functools import partial
from typing import BinaryIO, Literal
from zipfile import ZIP_STORED, ZipFile

from sqlalchemy.orm import Session

from fluctara.billing.resource_ledger import ResourceConflict
from fluctara.contracts.experience_bundle import (
    AUDIOVISUAL_FILES,
    BundleFilename,
    ExperienceReceipt,
    ExperienceRights,
    ExportExperienceBundle,
)
from fluctara.db.field_seal import PHISealCorruption
from fluctara.studio.experience_archive import ExperienceMedia, build_experience_archive
from fluctara.studio.experience_identity import ExperienceIdentity
from fluctara.studio.experience_lifetime import (
    ExperienceDeadlineExceeded as ExperienceDeadlineExceeded,
)
from fluctara.studio.experience_lifetime import ExperienceLifetime
from fluctara.studio.experience_projection import project_for_experience_bundle
from fluctara.studio.experience_rights import resolve_experience_references
from fluctara.studio.experience_safety_veto import evaluate_imported_experience_safety
from fluctara.studio.export_audiovisual_package import ASSET_FILES
from fluctara.studio.export_download import verify_studio_download_access
from fluctara.studio.export_lifecycle import StudioExportStores
from fluctara.studio.export_runtime import StudioExportRuntime


class ExperienceDownloadDenied(PermissionError):
    """The original completed output lacks a current exact owner/file ticket."""


class ExperienceStorageUnavailable(RuntimeError):
    """Explicit private file-processing storage cannot be configured or opened."""


class ExperienceDelivery(Iterator[bytes]):
    """One-owner bounded response that releases every spool on completion or close."""

    def __init__(
        self, chunks: Iterator[bytes], size: int, cleanup: ExitStack, checkpoint: Callable[[], None]
    ) -> None:
        """Take custody only after all metadata and original media identities are verified."""
        self._closed = False
        self._chunks = chunks
        self._cleanup = cleanup
        self._checkpoint = checkpoint
        self.content_length = size

    def __iter__(self) -> ExperienceDelivery:
        """Return this single-use response iterator."""
        return self

    def __next__(self) -> bytes:
        """Check elapsed budget and release resources after any terminal observation."""
        if self._closed:
            raise StopIteration
        try:
            self._checkpoint()
            return next(self._chunks)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        """Idempotently abandon owned source/spool custody, including before iteration."""
        self._closed = True
        self._cleanup.close()


@contextmanager
def experience_spool(root: str) -> Iterator[BinaryIO]:
    """Own one anonymous private working file beneath explicitly approved export storage."""
    with tempfile.TemporaryFile(mode="w+b", dir=root) as source:
        yield source


def _zip_chunks(archive: ZipFile, name: str, checkpoint: Callable[[], None]) -> Iterator[bytes]:
    """Read one original fixed-role AV member in bounded chunks without extraction."""
    with archive.open(name) as source:
        while data := source.read(65536):
            checkpoint()
            yield data


def prepare_experience_export(
    body: ExportExperienceBundle,
    owner: str,
    db: Session,
    stores: StudioExportStores,
    identity: ExperienceIdentity,
    runtime: StudioExportRuntime,
    ticket: str,
    *,
    merchant_id: str,
) -> ExperienceDelivery:
    """Project an original completed owned job into one signed portable file.

    Requires the existing two-minute exact download ticket as well as current
    account admission. Uses original encrypted verified result custody. Audio is
    streamed; AV uses one private anonymous bounded spool under approved export
    storage and copies only five original media roles. Every failure/close frees
    that custody. No new DSP, purchase bytes or source execution is admitted.
    """
    stores.jobs.assert_account_open(owner)
    job = stores.jobs.job(owner, body.operation_id)
    if job.state != "succeeded" or job.receipt is None:
        raise ResourceConflict("Experience requires completed original output")
    original = job.receipt
    if not verify_studio_download_access(
        owner, job.operation_id, original.artifact.artifact_sha256, ticket
    ):
        raise ExperienceDownloadDenied("Experience export download authorization is invalid")
    if body.projection == "teaching" and body.references:
        raise ValueError("Teaching cannot disclose private companion references")
    checkpoint = ExperienceLifetime(runtime.job_seconds).checkpoint

    portable = project_for_experience_bundle(job.manifest.portable.content(), body.projection)
    now = datetime.now(UTC)
    rights = ExperienceRights(
        projection=body.projection,
        claim_classification=body.claim_classification,
        references=resolve_experience_references(
            body.references, owner, db, merchant_id=merchant_id, now=now
        ),
    )
    receipt = ExperienceReceipt.model_validate(
        dict(
            project_sha256=portable.sha256,
            canonical_pcm_sha256=original.canonical_pcm_sha256,
            sample_rate_hz=original.sample_rate_hz,
            frame_count=original.frame_count,
            channels=original.channels,
            master_bit_depth=original.master_bit_depth,
            settings=job.manifest.settings,
            renderer=job.manifest.renderer,
            codec=original.codec,
            mastering=original.mastering,
        )
    )
    evaluate_imported_experience_safety(portable, receipt, rights)
    cleanup = ExitStack()
    try:
        source = stores.results.open_verified(owner, job.operation_id)
        cleanup.callback(source.close)
        if (source.receipt.sha256, source.receipt.size, source.receipt.media_type) != (
            original.artifact.artifact_sha256,
            original.artifact.byte_length,
            original.media_type,
        ):
            raise PHISealCorruption("Experience source differs from original receipt")
        media: list[ExperienceMedia] = []
        if job.manifest.settings.format == "audiovisual":
            runtime.prepare_storage()
            spool = cleanup.enter_context(experience_spool(runtime.export_root))
            written = 0
            for data in source:
                checkpoint()
                written += len(data)
                if written > runtime.max_audiovisual_bytes:
                    raise ValueError("Experience audiovisual input exceeds its original bound")
                spool.write(data)
            spool.seek(0)
            package = cleanup.enter_context(ZipFile(spool))
            entries = package.infolist()
            if (
                len(entries) != len(ASSET_FILES)
                or {item.filename for item in entries} != ASSET_FILES
                or any(
                    item.compress_type != ZIP_STORED
                    or item.flag_bits & 1
                    or item.file_size != item.compress_size
                    for item in entries
                )
            ):
                raise ValueError("Experience original audiovisual roles differ")
            for filename in sorted(AUDIOVISUAL_FILES):
                digest = hashlib.sha256()
                for data in _zip_chunks(package, filename, checkpoint):
                    digest.update(data)
                media.append(
                    ExperienceMedia(
                        filename,
                        package.getinfo(filename).file_size,
                        digest.hexdigest(),
                        partial(_zip_chunks, package, filename, checkpoint),
                    )
                )
        else:
            audio_names: dict[Literal["wav", "flac", "mp3"], BundleFilename] = {
                "wav": "audio.wav",
                "flac": "audio.flac",
                "mp3": "audio.mp3",
            }
            audio_filename = audio_names[job.manifest.settings.format]
            media.append(
                ExperienceMedia(
                    audio_filename,
                    original.artifact.byte_length,
                    original.artifact.artifact_sha256,
                    lambda: source,
                )
            )
        archive = build_experience_archive(
            portable, receipt, rights, tuple(media), identity, issued_at=now
        )
        stores.jobs.assert_account_open(owner)
        checkpoint()
        return ExperienceDelivery(archive.iter_bytes(), archive.content_length, cleanup, checkpoint)
    except BaseException:
        cleanup.close()
        raise
