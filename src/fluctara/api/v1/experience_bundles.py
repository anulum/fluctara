# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authenticated portable experience export and verified new-project import
"""Expose deliberate file sharing and current-authority import without new render admission."""

import asyncio
import hashlib
import json
import os
import sqlite3
from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, datetime
from functools import partial
from typing import Annotated
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import TypeAdapter
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from fluctara.api.v1.audio_accounting import assert_expected_account, audio_owner
from fluctara.api.v1.audio_resources import private_response
from fluctara.api.v1.deps import get_current_user_id
from fluctara.billing.resource_ledger import ResourceConflict
from fluctara.contracts.experience_bundle import (
    ExperienceCapabilities,
    ExperienceReferencePage,
    ExportExperienceBundle,
)
from fluctara.contracts.studio_project import RequestKey
from fluctara.db.deps import get_db
from fluctara.db.field_seal import PHISealError
from fluctara.size_limits import MAX_EXPERIENCE_BYTES
from fluctara.studio.experience_bundle import (
    ExperienceDeadlineExceeded,
    ExperienceDownloadDenied,
    ExperienceStorageUnavailable,
    experience_spool,
    prepare_experience_export,
)
from fluctara.studio.experience_identity import (
    ExperienceIdentity,
    ExperienceIdentityUnavailable,
    ExperienceIssuerUntrusted,
)
from fluctara.studio.experience_import import import_experience_project
from fluctara.studio.experience_lifetime import ExperienceLifetime
from fluctara.studio.experience_rights import (
    ExperienceRightsUnavailable,
    experience_reference_options,
)
from fluctara.studio.experience_safety_veto import ExperienceSafetyVetoError
from fluctara.studio.export_fence import StudioExportAccountRetired
from fluctara.studio.export_lifecycle import StudioExportStores, open_studio_export_stores
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.studio.store import StudioConflict, StudioPolicyError, StudioRevision
from fluctara.workspaces.references import (
    ReferenceConflictError,
    ReferenceNotFoundError,
    ReferenceWithdrawnError,
)

router = APIRouter(
    prefix="/api/v1/studio/experience-bundles",
    tags=["experience bundles"],
    dependencies=[Depends(private_response)],
)
Owner = Annotated[str, Depends(audio_owner)]
Database = Annotated[Session, Depends(get_db)]


def _processing_unavailable(error: Exception) -> HTTPException:
    """Keep processing deadlines and private-storage failures consistent across custody phases."""
    if isinstance(error, (ExperienceDeadlineExceeded, TimeoutError)):
        return HTTPException(504, "Experience processing exceeded its execution budget")
    return HTTPException(503, "Experience verification or private storage is unavailable")


def _run[Result](action: Callable[[], Result]) -> Result:
    """Map original domain refusals to fixed authored caller-safe responses."""
    try:
        return action()
    except KeyError, ReferenceNotFoundError:
        raise HTTPException(404, "Experience export or reference not found") from None
    except ExperienceDownloadDenied, StudioExportAccountRetired:
        raise HTTPException(
            403, "Experience export authorization is invalid or account processing is retired"
        ) from None
    except ResourceConflict, StudioConflict, ReferenceConflictError:
        raise HTTPException(
            409, "Experience project, reference or operation identity changed"
        ) from None
    except ReferenceWithdrawnError:
        raise HTTPException(
            410, "Experience reference access expired or its source was withdrawn"
        ) from None
    except (
        ExperienceIdentityUnavailable,
        ExperienceRightsUnavailable,
        ExperienceStorageUnavailable,
        StudioPolicyError,
        PHISealError,
        SQLAlchemyError,
        sqlite3.Error,
        OSError,
        ExperienceDeadlineExceeded,
    ) as error:
        raise _processing_unavailable(error) from None
    except ExperienceIssuerUntrusted:
        raise HTTPException(
            422, "Experience issuer is untrusted or its signature is invalid"
        ) from None
    except ExperienceSafetyVetoError:
        raise HTTPException(
            422,
            "Experience bundle contains an unverified clinical claim or unsafe sensory modulation",
        ) from None
    except ValueError, BadZipFile, UnicodeError:
        raise HTTPException(422, "Experience file, project, media or metadata is invalid") from None


def _stores(request: Request, owner: str) -> StudioExportStores:
    """Apply the original account retirement fence before processing any private file."""
    stores = open_studio_export_stores(request.app)
    stores.jobs.assert_account_open(owner)
    return stores


def _runtime(stores: StudioExportStores) -> StudioExportRuntime:
    """Refuse bad operator storage as unavailable, never as an invalid caller file."""
    try:
        return StudioExportRuntime.from_environment(stores.ledger.storage_path)
    except ValueError:
        raise ExperienceStorageUnavailable(
            "Experience storage configuration is unavailable"
        ) from None


@router.get("/capabilities", response_model=ExperienceCapabilities)
def experience_capabilities(request: Request, owner: Owner) -> ExperienceCapabilities:
    """Return separate public issuer pins and current local export/write availability.

    Keys originate in operator configuration, never in an uploaded file. Clients
    may retain only these public pins for offline reads; no keys are generated.
    Export being off does not disable compatible old-file readers.
    """

    def inspect() -> ExperienceCapabilities:
        """Observe actual file-only identity without starting rendering or touching secrets."""
        stores = _stores(request, owner)
        identity = ExperienceIdentity.from_environment()
        enabled = os.environ.get("FLUCTARA_EXPERIENCE_BUNDLES_ENABLED", "false") == "true"
        storage = True
        try:
            _runtime(stores)
        except ExperienceStorageUnavailable, OSError:
            storage = False
        return ExperienceCapabilities(
            trusted_keys=dict(identity.trusted_keys),
            export_enabled=enabled and identity.signer is not None and storage,
            import_enabled=os.environ.get("FLUCTARA_STUDIO_WRITES_ENABLED", "false") == "true"
            and storage,
            maximum_bytes=MAX_EXPERIENCE_BYTES,
        )

    return _run(inspect)


@router.get("/references", response_model=ExperienceReferencePage)
def experience_references(
    request: Request,
    owner: Owner,
    db: Database,
    cursor: Annotated[str | None, Query(max_length=1024)] = None,
) -> ExperienceReferencePage:
    """Offer current exact source and account-claimed purchase companions without credentials."""
    from fluctara.contracts.workspace_reference import Identifier

    def inspect() -> ExperienceReferencePage:
        """Resolve safe original metadata under current authenticated account custody."""
        _stores(request, owner)
        after: tuple[str, str] | None = None
        if cursor is not None:
            after = TypeAdapter(tuple[Identifier, Identifier]).validate_json(cursor, strict=True)
        choices, following = experience_reference_options(
            owner,
            db,
            merchant_id=os.environ.get("FLUCTARA_COMMERCE_OWNER_ID", ""),
            now=datetime.now(UTC),
            cursor=after,
        )
        return ExperienceReferencePage(
            references=choices,
            next_cursor=None if following is None else json.dumps(following, separators=(",", ":")),
        )

    return _run(inspect)


@router.post("/export")
def export_experience(
    body: ExportExperienceBundle,
    request: Request,
    owner: Owner,
    db: Database,
    ticket: Annotated[str, Header(alias="X-Fluctara-Export-Ticket", min_length=1, max_length=2048)],
) -> StreamingResponse:
    """Download one owned completed original export as private or teaching file.

    Requires current authentication and the existing exact file ticket. New bundle
    signing/export defaults off. No public URL, rerender or paid-media copy occurs.
    All source and spool custody closes on completion, failure or disconnect.
    """

    def deliver() -> StreamingResponse:
        """Prepare original verified custody before returning a bounded streaming response."""
        stores = _stores(request, owner)
        if os.environ.get("FLUCTARA_EXPERIENCE_BUNDLES_ENABLED", "false") != "true":
            raise HTTPException(503, "New experience bundle export is disabled")
        runtime = _runtime(stores)
        delivery = prepare_experience_export(
            body,
            owner,
            db,
            stores,
            ExperienceIdentity.from_environment(),
            runtime,
            ticket,
            merchant_id=os.environ.get("FLUCTARA_COMMERCE_OWNER_ID", ""),
        )
        return StreamingResponse(
            delivery,
            media_type="application/zip",
            headers={
                "Cache-Control": "private, no-store",
                "Content-Length": str(delivery.content_length),
                "Content-Disposition": (
                    f'attachment; filename="fluctara-{body.projection}-experience.zip"'
                ),
            },
            background=BackgroundTask(delivery.close),
        )

    return _run(deliver)


def _upload_length(request: Request) -> int | None:
    """Validate the ZIP headers before allocating temporary storage.

    Parameters
    ----------
    request : Request
        Incoming experience import.

    Returns
    -------
    int | None
        Declared byte count, or None for an upload without a length header.

    Raises
    ------
    HTTPException
        The media type, length syntax or whole-file size is invalid.
    """
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/zip":
        raise HTTPException(415, "Experience import requires an application/zip file")
    declared = request.headers.get("content-length")
    if declared is None:
        return None
    try:
        length = int(declared)
    except ValueError:
        raise HTTPException(422, "Experience file length is invalid") from None
    if length < 1 or length > MAX_EXPERIENCE_BYTES:
        raise HTTPException(413, "Experience file exceeds its whole-file bound")
    return length


@router.post("/import", response_model=StudioRevision, status_code=201)
async def import_experience(
    request: Request,
    owner: Annotated[str, Depends(get_current_user_id)],
    db: Database,
    key: Annotated[RequestKey, Header(alias="Idempotency-Key")],
) -> StudioRevision:
    """Bound the whole raw ZIP upload and verify all bytes before a new owner-scoped save.

    An exact retry with the same bundle/key replays its original project. A changed
    bundle conflicts even when its projected project is identical. Uploaded files
    are private anonymous temporary custody, closed on abort or any refusal. No
    archive path is extracted and references are revalidated online before commit.

    The expected-account guard (``X-Fluctara-Account-ID``) is applied only after the
    whole upload has been read. Refusing earlier would close the connection with upload
    bytes unread, and a proxy still sending them would turn the authored 409 into a
    connection reset. A disconnect during upload ends the read with internal
    status 499 and releases the spool before any project is saved.
    """
    length = _upload_length(request)
    stores = _run(lambda: _stores(request, owner))
    runtime = _run(lambda: _runtime(stores))
    _run(runtime.prepare_storage)
    try:
        with ExitStack() as cleanup:
            source = _run(lambda: cleanup.enter_context(experience_spool(runtime.export_root)))
            size = 0
            digest = hashlib.sha256()
            lifetime = ExperienceLifetime(runtime.job_seconds)

            try:
                async with asyncio.timeout(runtime.job_seconds):
                    try:
                        async for data in request.stream():
                            size += len(data)
                            if size > MAX_EXPERIENCE_BYTES:
                                raise HTTPException(
                                    413, "Experience file exceeds its whole-file bound"
                                )
                            await run_in_threadpool(_run, partial(source.write, data))
                            digest.update(data)
                    except ClientDisconnect:
                        raise HTTPException(499, "Upload interrupted") from None
                    if length is not None and size != length:
                        raise HTTPException(422, "Experience file differs from its declared length")
                    assert_expected_account(request, owner)
                    await run_in_threadpool(_run, lambda: source.seek(0))
                    return await run_in_threadpool(
                        _run,
                        lambda: import_experience_project(
                            source,
                            digest.hexdigest(),
                            key,
                            owner,
                            db,
                            stores,
                            ExperienceIdentity.from_environment(),
                            lifetime.checkpoint,
                            merchant_id=os.environ.get("FLUCTARA_COMMERCE_OWNER_ID", ""),
                            writes_enabled=os.environ.get("FLUCTARA_STUDIO_WRITES_ENABLED", "false")
                            == "true",
                        ),
                    )
            except TimeoutError as error:
                raise _processing_unavailable(error) from None
            finally:
                lifetime.cancel()
    except OSError as error:
        raise _processing_unavailable(error) from None
