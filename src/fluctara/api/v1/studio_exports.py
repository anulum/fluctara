# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authenticated saved-revision audio exports
"""Admit frozen Studio jobs and deliver completed files with expiring authorization."""

from __future__ import annotations

import sqlite3
import subprocess
import time
from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from fluctara.api.v1.audio_accounting import audio_owner
from fluctara.api.v1.audio_resources import private_response
from fluctara.api.v1.listening import resolve_listening_policy
from fluctara.audiovisual.programme_video_visuals import FIGURE_COLOURS
from fluctara.billing.resource_ledger import (
    ResourceCapacityExceeded,
    ResourceConflict,
    ResourceIntent,
)
from fluctara.billing.resource_results import ResourceStorageFull
from fluctara.billing.resource_schema import ResourceSchemaError
from fluctara.contracts.studio_audiovisual import (
    AudiovisualFigureCapability,
    StudioAudiovisualCapabilities,
    StudioAudiovisualSettings,
)
from fluctara.contracts.studio_export import (
    StudioExportDownloadAccess,
    StudioExportJob,
    StudioExportPage,
    SubmitStudioExport,
    studio_export_manifest_digest,
)
from fluctara.contracts.studio_timeline import StudioTimelineContent
from fluctara.db.deps import get_db
from fluctara.db.field_seal import PHISealCorruption, PHISealError
from fluctara.logging import get_logger
from fluctara.middleware.quota_manager import RESOURCE_QUOTAS
from fluctara.studio.export_download import studio_download_access, verify_studio_download_access
from fluctara.studio.export_fence import StudioExportAccountRetired
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_lifecycle import (
    StudioExportStores,
    open_studio_export_stores,
    studio_export_worker,
)
from fluctara.studio.export_manifest import freeze_studio_export
from fluctara.studio.export_runtime import StudioExportRuntime, StudioExportRuntimeUnavailable
from fluctara.studio.export_store import STUDIO_EXPORT_RESOURCE, StudioExportStore
from fluctara.studio.store import StudioConflict, StudioNotFound, StudioPolicyError, StudioStore
from fluctara.visualization.vocabulary import figure

logger = get_logger(__name__)
router = APIRouter(
    prefix="/api/v1/studio/exports",
    tags=["studio exports"],
    dependencies=[Depends(private_response)],
)
UserId = Annotated[str, Depends(audio_owner)]
Database = Annotated[Session, Depends(get_db)]
Operation = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
Result = TypeVar("Result")


def _run(action: Callable[[], Result]) -> Result:
    """Map domain refusal to fixed caller-safe text; keep interpreter details internal."""
    try:
        return action()
    except (KeyError, StudioNotFound):
        raise HTTPException(404, "Studio export or saved revision not found") from None
    except StudioExportAccountRetired:
        raise HTTPException(403, "Studio export processing was retired for this account") from None
    except StudioExportRuntimeUnavailable:
        raise HTTPException(503, "Studio export renderer or codec is unavailable") from None
    except ResourceCapacityExceeded:
        raise HTTPException(429, "Studio export capacity is exhausted") from None
    except (ResourceConflict, StudioConflict):
        raise HTTPException(409, "Studio export identity or state changed") from None
    except (PHISealError, ResourceSchemaError, ResourceStorageFull, StudioPolicyError):
        raise HTTPException(503, "Studio export custody is unavailable") from None
    except ValueError:
        raise HTTPException(422, "Invalid Studio export settings") from None
    except (OSError, sqlite3.Error, ImportError):
        raise HTTPException(503, "Studio export execution storage is unavailable") from None
    except HTTPException:
        raise
    except Exception:
        logger.exception("studio_export_request_failed")
        raise HTTPException(500, "Studio export request could not be completed") from None


def _stores(request: Request, owner: str) -> StudioExportStores:
    """Require the current account's optional processing to remain open for every product route."""
    stores = open_studio_export_stores(request.app)
    stores.jobs.assert_account_open(owner)
    return stores


def _completed(jobs: StudioExportStore, owner: str, operation_id: str) -> StudioExportJob:
    """Require owned completed custody before signing or exposing retained output."""
    job = jobs.job(owner, operation_id)
    if job.state != "succeeded":
        raise HTTPException(409, "Studio export has no completed file")
    return job


def _submit(body: SubmitStudioExport, request: Request, owner: str, db: Session) -> StudioExportJob:
    """Replay original custody or atomically reserve one verified original saved revision."""
    stores = _stores(request, owner)
    original = stores.jobs.for_intent(owner, body.idempotency_key)
    if original is not None:
        frozen = original.manifest
        if (
            frozen.project_id != body.project_id
            or frozen.revision != body.revision
            or frozen.portable.sha256 != body.content_sha256
            or frozen.settings != body.settings
        ):
            raise ResourceConflict("Studio export intent already holds different original input")
        if original.state == "queued" and stores.worker is not None:
            stores.worker.notify()
        return original
    try:
        runtime = StudioExportRuntime.from_environment(stores.ledger.storage_path)
    except ValueError:
        raise HTTPException(503, "Studio export execution configuration is unavailable") from None
    if not runtime.admission_enabled:
        raise HTTPException(503, "New Studio export admission is disabled")
    audiovisual = isinstance(body.settings, StudioAudiovisualSettings)
    if audiovisual and not runtime.audiovisual_enabled:
        raise HTTPException(503, "New audiovisual export admission is disabled")
    revision = StudioStore(db).get(owner, body.project_id, revision=body.revision)
    encoder, _ = runtime.codec_paths(body.settings.format)
    renderer = studio_renderer_identity(
        ffmpeg=encoder if body.settings.format != "wav" else None,
        ffprobe=runtime.audiovisual_probe_path() if audiovisual else None,
    )
    if (
        isinstance(revision.content, StudioTimelineContent)
        and renderer.toolchain.get("native") != "studio-streams.v1"
    ):
        raise StudioExportRuntimeUnavailable("Studio timeline native renderer is unavailable")
    manifest = freeze_studio_export(
        revision,
        body,
        renderer,
        max_duration_s=runtime.max_duration_s,
        max_master_bytes=runtime.max_master_bytes,
    )
    runtime.check_input(manifest)
    master_bytes = 44 + manifest.frame_count * 2 * (manifest.settings.bit_depth // 8)
    stores.results.ensure_capacity(master_bytes * 2 + 2**20 if audiovisual else master_bytes)
    worker = studio_export_worker(stores, runtime)
    policy = resolve_listening_policy(request, owner)
    now = int(time.time())
    start, end = stores.ledger.technical_window(owner, now=now)
    operation = stores.ledger.reserve(
        ResourceIntent(
            owner,
            body.idempotency_key,
            STUDIO_EXPORT_RESOURCE,
            studio_export_manifest_digest(manifest),
            "technical-capacity.v1",
            policy.tier,
            start,
            end,
            RESOURCE_QUOTAS[policy.tier.lower()][STUDIO_EXPORT_RESOURCE],
        ),
        now=now,
        within=stores.jobs.admission(manifest),
    )
    worker.notify()
    return stores.jobs.job(owner, operation.operation_id)


@router.post("", response_model=StudioExportJob, status_code=202)
def submit_export(
    body: SubmitStudioExport, request: Request, user_id: UserId, db: Database
) -> StudioExportJob:
    """Submit an exact owned saved revision with explicit quality and stable replay identity.

    Returns the actual durable job, including an original replay after admission stops.
    New jobs require verified membership capacity, local bounds and encrypted custody.
    """
    return _run(lambda: _submit(body, request, user_id, db))


@router.get("", response_model=StudioExportPage)
def list_exports(
    request: Request,
    user_id: UserId,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    after: Annotated[str, Query(pattern=r"^([0-9a-f]{32})?$")] = "",
) -> StudioExportPage:
    """Page only owned export jobs; reads do not reserve capacity or start computation."""

    return _run(lambda: _stores(request, user_id).jobs.page(user_id, after=after, limit=limit))


@router.get("/capabilities", response_model=StudioAudiovisualCapabilities)
def audiovisual_capabilities(request: Request, user_id: UserId) -> StudioAudiovisualCapabilities:
    """Describe actual export scenes and operator admission without reserving a job.

    Scene identifiers come from the existing server palette and vocabulary.
    Availability is neither a membership grant nor physical output qualification.
    Missing operator configuration remains an explicit unavailable state.
    """

    def inspect() -> StudioAudiovisualCapabilities:
        """Observe bounded local media capability while preserving original account fencing."""
        stores = _stores(request, user_id)
        available = False
        reason = "Audiovisual export admission is disabled"
        maximum_bytes = 256 * 2**20
        try:
            runtime = StudioExportRuntime.from_environment(stores.ledger.storage_path)
            maximum_bytes = runtime.max_audiovisual_bytes
            if runtime.admission_enabled and runtime.audiovisual_enabled:
                encoder, _ = runtime.codec_paths("audiovisual")
                studio_renderer_identity(ffmpeg=encoder, ffprobe=runtime.audiovisual_probe_path())
                available = True
                reason = "Available for an owned saved revision after normal export admission"
        except (
            ValueError,
            OSError,
            ImportError,
            subprocess.SubprocessError,
            StudioExportRuntimeUnavailable,
        ):
            reason = "Audiovisual export configuration or media execution is unavailable"
        return StudioAudiovisualCapabilities(
            available=available,
            reason=reason,
            figures=[
                AudiovisualFigureCapability(id=name, title=figure(name).title)
                for name in FIGURE_COLOURS
            ],
            maximum_package_bytes=maximum_bytes,
        )

    return _run(inspect)


@router.get("/{operation_id}", response_model=StudioExportJob)
def read_export(operation_id: Operation, request: Request, user_id: UserId) -> StudioExportJob:
    """Read exact owner-scoped state, original settings and completed measured provenance."""
    return _run(lambda: _stores(request, user_id).jobs.job(user_id, operation_id))


@router.post("/{operation_id}/cancel", response_model=StudioExportJob)
def cancel_export(operation_id: Operation, request: Request, user_id: UserId) -> StudioExportJob:
    """Request cancellation; running work remains charged until its process truly stops."""

    def cancel() -> StudioExportJob:
        """Delegate cancellation to original job/ledger custody, preserving completed assets."""
        stores = _stores(request, user_id)
        return stores.jobs.request_cancel(stores.ledger, user_id, operation_id)

    return _run(cancel)


@router.post("/{operation_id}/download-access", response_model=StudioExportDownloadAccess)
def download_access(
    operation_id: Operation, request: Request, user_id: UserId
) -> StudioExportDownloadAccess:
    """Issue a two-minute account/file-bound ticket for an owned completed artifact."""

    def issue() -> StudioExportDownloadAccess:
        """Require completed encrypted custody before minting the purpose-specific ticket."""
        job = _completed(_stores(request, user_id).jobs, user_id, operation_id)
        assert job.receipt is not None
        return studio_download_access(user_id, operation_id, job.receipt.artifact.artifact_sha256)

    return _run(issue)


@router.get("/{operation_id}/download")
def download_export(
    operation_id: Operation,
    request: Request,
    user_id: UserId,
    ticket: Annotated[str, Header(alias="X-Fluctara-Export-Ticket", min_length=1, max_length=2048)],
) -> StreamingResponse:
    """Stream verified bounded bytes after current authentication and exact ticket validation.

    Ticket headers keep authorization out of URLs. Invalid, expired or foreign tickets
    refuse before opening delivery; encrypted spool cleanup also runs on client exit.
    """

    def deliver() -> StreamingResponse:
        """Bind signed permission, completed receipt and actual encrypted file before delivery."""
        stores = _stores(request, user_id)
        job = _completed(stores.jobs, user_id, operation_id)
        assert job.receipt is not None
        receipt = job.receipt
        if not verify_studio_download_access(
            user_id, operation_id, receipt.artifact.artifact_sha256, ticket
        ):
            raise HTTPException(403, "Studio export download authorization expired or is invalid")
        stream = stores.results.open_verified(user_id, operation_id)
        if (stream.receipt.sha256, stream.receipt.size, stream.receipt.media_type) != (
            receipt.artifact.artifact_sha256,
            receipt.artifact.byte_length,
            receipt.media_type,
        ):
            stream.close()
            raise PHISealCorruption("Studio export file differs from completed provenance")
        return StreamingResponse(
            stream,
            media_type=receipt.media_type,
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f'attachment; filename="{receipt.artifact.filename}"',
                "Content-Length": str(receipt.artifact.byte_length),
                "X-Fluctara-Artifact-SHA256": receipt.artifact.artifact_sha256,
                "X-Fluctara-PCM-SHA256": receipt.canonical_pcm_sha256,
            },
            background=BackgroundTask(stream.close),
        )

    return _run(deliver)
