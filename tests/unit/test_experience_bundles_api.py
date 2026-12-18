# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable experience bundle API qualification
"""Mount actual file/project owners with original auth and binary middleware.

These owner-specific refusal cases isolate unrelated route construction. The
integration matrix and real browser tests separately exercise create_app wiring.
"""

import asyncio
import json
import resource
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.experience_bundles import router as bundles_router
from fluctara.api.v1.studio_projects import router as projects_router
from fluctara.contracts.experience_bundle import (
    ExperiencePurchaseReference,
    ExperienceRights,
)
from fluctara.contracts.purchase_access import PurchaseAsset
from fluctara.middleware.auth import AuthMiddleware
from fluctara.middleware.input_validator import InputValidatorMiddleware
from fluctara.platform.auth import get_auth_secret
from fluctara.size_limits import MAX_EXPERIENCE_BYTES
from fluctara.studio.experience_archive import build_experience_archive, read_experience_archive
from fluctara.studio.export_download import studio_download_access
from fluctara.studio.export_lifecycle import open_studio_export_stores, stop_studio_exports
from fluctara.studio.export_privacy import retire_studio_export_processing
from tests.integration.test_studio_export_store import ExportStores, intent, manifest
from tests.integration.test_studio_exports_api import OWNER
from tests.integration.test_studio_exports_api import export_client as export_client
from tests.unit.test_experience_archive import archive_case
from tests.unit.test_experience_bundle import retained_original
from tests.unit.test_experience_identity import configured_identity

BUNDLES = "/api/v1/studio/experience-bundles"


@pytest.mark.asyncio
async def test_actual_chunked_upload_limit_and_elapsed_upload_are_bounded(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Send actual ASGI chunks without a declared length; bound the file and a stalled sender."""
    configured_identity(monkeypatch)
    headers = {
        **dict(export_client.headers),
        "Content-Type": "application/zip",
        "Idempotency-Key": "bounded-chunks",
    }

    async def oversized() -> AsyncIterator[bytes]:
        """Stream real bounded reusable chunks rather than allocating a whole oversized body."""
        chunk = b"x" * 2**20
        for _ in range(259):
            yield chunk

    async def delayed() -> AsyncIterator[bytes]:
        """Leave a genuine in-progress upload past the original selected operator budget."""
        yield b"PK"
        await asyncio.sleep(1.1)
        yield b"incomplete"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=export_client.app), base_url="http://testserver"
    ) as client:
        response = await client.post(f"{BUNDLES}/import", content=oversized(), headers=headers)
        assert response.status_code == 413, response.text
        assert not list((tmp_path / "exports").iterdir())
        monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_JOB_SECONDS", "1")
        response = await client.post(f"{BUNDLES}/import", content=delayed(), headers=headers)
        assert response.status_code == 504, response.text
        assert not list((tmp_path / "exports").iterdir())


@pytest.mark.asyncio
async def test_a_changed_account_is_refused_only_after_the_whole_upload_is_read(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read every upload chunk before the expected-account 409, so no proxy sees a reset.

    A refusal sent while upload bytes are still unread closes the connection under them,
    and a proxy still writing those bytes reports a reset instead of the authored 409.
    """
    configured_identity(monkeypatch)
    headers = {
        **dict(export_client.headers),
        "Content-Type": "application/zip",
        "Idempotency-Key": "account-fence",
        "X-Fluctara-Account-ID": "another-account",
    }
    chunks_read = 0

    async def upload() -> AsyncIterator[bytes]:
        """Stream eight genuine chunks and count how many the route consumed."""
        nonlocal chunks_read
        for _ in range(8):
            chunks_read += 1
            yield b"x" * 65_536

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=export_client.app), base_url="http://testserver"
    ) as client:
        response = await client.post(f"{BUNDLES}/import", content=upload(), headers=headers)
    assert response.status_code == 409, response.text
    assert response.json() == {
        "detail": "Account changed; reopen the render in the current account"
    }
    assert chunks_read == 8


@pytest.mark.parametrize("buffered", [False, True])
def test_actual_private_file_quota_refusal_never_exposes_interpreter_errors(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch, buffered: bool
) -> None:
    """A real owned process file-size limit exercises write, flush and close failure custody."""
    case = archive_case(monkeypatch)
    body = b"PK" if buffered else case.raw
    assert export_client.get(f"{BUNDLES}/capabilities").status_code == 200
    previous_limit = resource.getrlimit(resource.RLIMIT_FSIZE)
    previous_signal = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    try:
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, previous_limit[1]))
        response = export_client.post(
            f"{BUNDLES}/import",
            content=body,
            headers={"Content-Type": "application/zip", "Idempotency-Key": "private-quota"},
        )
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, previous_limit)
        signal.signal(signal.SIGXFSZ, previous_signal)
    assert response.status_code == 503
    assert "OSError" not in response.text and "File too large" not in response.text


@pytest.fixture
def app(request: pytest.FixtureRequest) -> FastAPI:
    """Mount the real owned routers and authentication without replacing domain services."""

    @asynccontextmanager
    async def lifetime(application: FastAPI) -> AsyncIterator[None]:
        """Close genuine original stores when this owned API fixture shuts down."""
        try:
            yield
        finally:
            stop_studio_exports(application)

    application = FastAPI(lifespan=lifetime)
    validation = getattr(request, "param", True)
    assert isinstance(validation, bool)
    if validation:
        application.add_middleware(
            InputValidatorMiddleware, streamed_zip_paths={BUNDLES + "/import": MAX_EXPERIENCE_BYTES}
        )
    application.add_middleware(AuthMiddleware, secret=get_auth_secret())
    application.include_router(bundles_router)
    application.include_router(projects_router)
    return application


@pytest.mark.parametrize("app", [False], indirect=True)
def test_router_enforces_header_syntax_when_optional_text_middleware_is_absent(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The actual router remains independently bounded when mounted with only original auth."""
    case = archive_case(monkeypatch)
    response = export_client.post(
        f"{BUNDLES}/import",
        content=case.raw,
        headers={
            "Content-Type": "application/zip",
            "Content-Length": "invalid",
            "Idempotency-Key": "invalid-declaration",
        },
    )
    assert response.status_code == 422, response.text


def test_original_completed_queued_and_retired_jobs_keep_exact_http_authority(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise delivery, conflict and retirement through real encrypted original custody."""
    identity = configured_identity(monkeypatch)
    monkeypatch.setenv("FLUCTARA_EXPERIENCE_BUNDLES_ENABLED", "true")
    assert isinstance(export_client.app, FastAPI)
    domain = open_studio_export_stores(export_client.app)
    domain.ledger.technical_window(OWNER, now=110)
    operation = retained_original(
        ExportStores(domain.ledger.storage_path, domain.ledger, domain.results, domain.jobs),
        owner=OWNER,
    )
    job = domain.jobs.job(OWNER, operation)
    assert job.receipt is not None
    ticket = studio_download_access(OWNER, operation, job.receipt.artifact.artifact_sha256).ticket
    body = {"operation_id": operation, "projection": "private"}
    response = export_client.post(
        f"{BUNDLES}/export", json=body, headers={"X-Fluctara-Export-Ticket": ticket}
    )
    assert response.status_code == 200, response.text
    assert int(response.headers["content-length"]) == len(response.content)
    assert response.headers["cache-control"] == "private, no-store"
    assert (
        read_experience_archive(BytesIO(response.content), identity).portable.sha256
        == job.manifest.portable.sha256
    )
    assert (
        export_client.post(
            f"{BUNDLES}/export", json=body, headers={"X-Fluctara-Export-Ticket": "invalid"}
        ).status_code
        == 403
    )
    value = manifest()
    queued = domain.ledger.reserve(
        intent(value, owner=OWNER, key="queued"), now=110, within=domain.jobs.admission(value)
    )
    assert (
        export_client.post(
            f"{BUNDLES}/export",
            json={"operation_id": queued.operation_id, "projection": "private"},
            headers={"X-Fluctara-Export-Ticket": ticket},
        ).status_code
        == 409
    )
    assert retire_studio_export_processing(domain.ledger.storage_path, OWNER)
    assert export_client.get(f"{BUNDLES}/capabilities").status_code == 403
    assert (
        export_client.post(
            f"{BUNDLES}/export", json=body, headers={"X-Fluctara-Export-Ticket": ticket}
        ).status_code
        == 403
    )


def test_valid_signed_file_cannot_revive_expired_purchase_companions(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fresh original authority refuses a signed expired snapshot before any project is created."""
    case = archive_case(monkeypatch)
    rights = ExperienceRights(
        projection="private",
        references=(
            ExperiencePurchaseReference(
                purchase_id="original-purchase",
                asset=PurchaseAsset(
                    asset_id="original-asset",
                    artifact_sha256="a" * 64,
                    byte_length=16,
                    media_type="audio/flac",
                ),
                media_licence_version="1.0.0",
                expires_at=datetime.now(UTC) - timedelta(seconds=1),
            ),
        ),
    )
    raw = b"".join(
        build_experience_archive(
            case.portable,
            case.receipt,
            rights,
            case.media,
            case.identity,
            issued_at=datetime.now(UTC),
        ).iter_bytes()
    )
    response = export_client.post(
        f"{BUNDLES}/import",
        content=raw,
        headers={"Content-Type": "application/zip", "Idempotency-Key": "expired-authority"},
    )
    assert response.status_code == 410, response.text
    assert export_client.get("/api/v1/studio/projects").json() == []


def test_mounted_import_bounds_safe_refusals_and_read_preserving_rollback(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use actual complete signed bytes through mounted auth, binary policy and original SQL."""
    client = export_client
    case = archive_case(monkeypatch)
    headers = {"Content-Type": "application/zip", "Idempotency-Key": "original-whole-file"}
    assert (
        client.post(
            f"{BUNDLES}/import",
            content=case.raw,
            headers={**headers, "Content-Type": "application/json"},
        ).status_code
        == 415
    )
    for length, status in (
        ("invalid", 400),
        ("-1", 413),
        (str(258 * 2**20 + 1), 413),
        (str(len(case.raw) + 1), 422),
    ):
        response = client.post(
            f"{BUNDLES}/import", content=case.raw, headers={**headers, "Content-Length": length}
        )
        assert response.status_code == status, response.text
    assert (
        client.post(
            f"{BUNDLES}/import", content=b"not a complete archive", headers=headers
        ).status_code
        == 422
    )
    untrusted = case.identity.trusted_keys
    monkeypatch.delenv("FLUCTARA_EXPERIENCE_KEY_ID")
    monkeypatch.delenv("FLUCTARA_EXPERIENCE_SIGNING_KEY_B64")
    monkeypatch.setenv("FLUCTARA_EXPERIENCE_TRUSTED_KEYS_JSON", "{}")
    assert client.post(f"{BUNDLES}/import", content=case.raw, headers=headers).status_code == 422
    monkeypatch.setenv("FLUCTARA_EXPERIENCE_TRUSTED_KEYS_JSON", json.dumps(dict(untrusted)))
    imported = client.post(f"{BUNDLES}/import", content=case.raw, headers=headers)
    assert imported.status_code == 201, imported.text
    assert (
        client.post(f"{BUNDLES}/import", content=case.raw, headers=headers).json()
        == imported.json()
    )
    monkeypatch.setenv("FLUCTARA_STUDIO_WRITES_ENABLED", "false")
    assert client.post(f"{BUNDLES}/import", content=case.raw, headers=headers).status_code == 503
    read = client.get(f"/api/v1/studio/projects/{imported.json()['project_id']}")
    assert read.status_code == 200 and read.json()["sha256"] == case.portable.sha256
    assert read_experience_archive(BytesIO(case.raw), case.identity).portable == case.portable
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_ROOT", "invalid-relative-private-root")
    assert client.post(f"{BUNDLES}/import", content=case.raw, headers=headers).status_code == 503
    caps = client.get(f"{BUNDLES}/capabilities")
    assert (
        caps.status_code == 200
        and not caps.json()["import_enabled"]
        and not caps.json()["export_enabled"]
    )
    client.headers.pop("Authorization")
    assert client.post(f"{BUNDLES}/import", content=case.raw, headers=headers).status_code == 401


def test_mounted_reference_paging_and_export_admission_refuse_without_new_render(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read real procedural companions and refuse unavailable job, issuer and authority safely."""
    configured_identity(monkeypatch)
    client = export_client
    page = client.get(f"{BUNDLES}/references")
    assert page.status_code == 200 and len(page.json()["references"]) == 7
    assert page.json()["next_cursor"] is None
    assert client.get(f"{BUNDLES}/references", params={"cursor": "[]"}).status_code == 422
    assert (
        client.get(f"{BUNDLES}/references", params={"cursor": '["purchase","asset"]'}).json()[
            "references"
        ]
        == []
    )
    request = {"operation_id": "a" * 32, "projection": "private"}
    headers = {"X-Fluctara-Export-Ticket": "invalid-original-ticket"}
    assert client.post(f"{BUNDLES}/export", json=request, headers=headers).status_code == 503
    monkeypatch.setenv("FLUCTARA_EXPERIENCE_BUNDLES_ENABLED", "true")
    assert client.post(f"{BUNDLES}/export", json=request, headers=headers).status_code == 404
    monkeypatch.setenv("FLUCTARA_COMMERCE_OWNER_ID", "merchant-with-unavailable-authority-tables")
    refused = client.get(f"{BUNDLES}/references")
    assert refused.status_code == 503
    assert "SELECT" not in refused.text and "sqlite" not in refused.text
