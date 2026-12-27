# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authenticated Studio export entry points
"""Exercise the mounted export API without replacing authentication or storage."""

import hashlib
import json
import os
import site
import subprocess
import sys
import time
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from typing import Literal

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import Session

from fluctara.api.v1 import billing
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.contracts.studio_export import StudioExportJob
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.adapters import SQLiteBillingRightsAdapter
from fluctara.privacy.rights import ComponentStatus, RightsOperation
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.studio.export_download import DOWNLOAD_PURPOSE

BASE = "/api/v1/studio/exports"
OWNER = "studio-export-owner"


@pytest.fixture
def export_client(
    app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Use mounted authentication, real SQL sessions and genuine local membership authority."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-export-key")
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORTS_ENABLED", "true")
    monkeypatch.setenv("FLUCTARA_STUDIO_WRITES_ENABLED", "true")
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    # Bind the supported local provider, not an invented entitlement or response mock.
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "projects.db"), connect_args={"check_same_thread": False}
    )
    for model in (StudioProjectRecord, StudioRevisionRecord):
        table = model.__table__
        assert isinstance(table, Table)
        table.create(engine)

    def database() -> Iterator[Session]:
        """Supply actual private SQL sessions through the existing request dependency."""
        with Session(engine) as db:
            yield db

    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = database
    try:
        with TestClient(app) as client:
            client.headers["Authorization"] = "Bearer " + create_token(OWNER, get_auth_secret())
            yield client
        assert not hasattr(app.state, "studio_export_stores")
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        engine.dispose()


def saved_request(client: TestClient, kind: Literal["generator", "timeline"]) -> dict[str, object]:
    """Create a real owned revision and name its observed original digest for submission."""
    if kind == "timeline":
        content: object = json.loads(
            (Path(__file__).parents[1] / "fixtures/studio-timeline.json").read_text()
        )
    else:
        content = {
            "title": "Saved original generator",
            "settings": {"generator": "binaural", "parameters": {"duration_s": 0.2}},
        }
    created = client.post(
        "/api/v1/studio/projects", json={"idempotency_key": "saved-original", "content": content}
    )
    assert created.status_code == 201, created.text
    revision = created.json()
    return {
        "idempotency_key": "saved-original-export",
        "project_id": revision["project_id"],
        "revision": revision["revision"],
        "content_sha256": revision["sha256"],
    }


def completed(client: TestClient, operation_id: str) -> StudioExportJob:
    """Poll real persisted state with a finite deadline; no guessed percentage or fake response."""
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        response = client.get(f"{BASE}/{operation_id}")
        assert response.status_code == 200, response.text
        job = StudioExportJob.model_validate_json(response.content)
        if job.state in {"failed", "cancelled", "succeeded"}:
            assert job.state == "succeeded", job.failure
            return job
        time.sleep(0.02)
    pytest.fail("Actual export did not complete within its test execution budget")


@pytest.mark.parametrize("kind", ["generator", "timeline"])
@pytest.mark.parametrize("format_name", ["wav", "flac", "mp3"])
def test_saved_revision_to_real_worker_to_authenticated_download_and_decode(
    export_client: TestClient, kind: Literal["generator", "timeline"], format_name: str
) -> None:
    """Exercise the mounted saved-project/export/worker/file chain for every supported codec."""
    client = export_client
    body = {**saved_request(client, kind), "settings": {"format": format_name, "bit_depth": 24}}
    response = client.post(BASE, json=body)
    assert response.status_code == 202, response.text
    operation_id = response.json()["operation_id"]
    job = completed(client, operation_id)
    assert job.receipt is not None
    assert client.post(BASE, json=body).json()["operation_id"] == operation_id
    assert client.get(BASE).json()["jobs"][0]["operation_id"] == operation_id
    access = client.post(f"{BASE}/{operation_id}/download-access")
    assert access.status_code == 200, access.text
    ticket = access.json()["ticket"]
    assert access.json()["expires_at"] > time.time()
    download = client.get(
        f"{BASE}/{operation_id}/download", headers={"X-Fluctara-Export-Ticket": ticket}
    )
    assert download.status_code == 200, download.text
    assert download.headers["cache-control"] == "private, no-store"
    assert hashlib.sha256(download.content).hexdigest() == job.receipt.artifact.artifact_sha256
    decoded, rate = sf.read(BytesIO(download.content), dtype="float64", always_2d=True)
    assert rate == job.manifest.sample_rate_hz
    assert decoded.shape == (job.manifest.frame_count, 2)
    assert np.isfinite(decoded).all() and np.max(np.abs(decoded)) > 0.05
    invalid = client.get(
        f"{BASE}/{operation_id}/download", headers={"X-Fluctara-Export-Ticket": "invalid"}
    )
    assert invalid.status_code == 403
    expired = create_token("expired", get_auth_secret(), ttl_s=-1, token_type=DOWNLOAD_PURPOSE)
    assert (
        client.get(
            f"{BASE}/{operation_id}/download", headers={"X-Fluctara-Export-Ticket": expired}
        ).status_code
        == 403
    )
    client.headers["Authorization"] = "Bearer " + create_token("foreign", get_auth_secret())
    assert client.get(f"{BASE}/{operation_id}").status_code == 404
    assert client.post(f"{BASE}/{operation_id}/cancel").status_code == 404
    assert client.get(BASE).json()["jobs"] == []
    assert (
        client.get(
            f"{BASE}/{operation_id}/download", headers={"X-Fluctara-Export-Ticket": ticket}
        ).status_code
        == 404
    )
    client.headers.pop("Authorization")
    assert (
        client.get(
            f"{BASE}/{operation_id}/download", headers={"X-Fluctara-Export-Ticket": ticket}
        ).status_code
        == 401
    )


def test_stale_digest_and_admission_rollback_preserve_original_completed_file(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bad input reserves nothing; disabling admission keeps original replays and downloads."""
    client = export_client
    body = saved_request(client, "generator")
    assert client.post(BASE, json={**body, "content_sha256": "0" * 64}).status_code == 409
    assert client.get(BASE).json()["jobs"] == []
    response = client.post(BASE, json=body)
    assert response.status_code == 202, response.text
    operation_id = response.json()["operation_id"]
    job = completed(client, operation_id)
    assert job.receipt is not None
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORTS_ENABLED", "false")
    assert client.post(BASE, json=body).json()["operation_id"] == operation_id
    assert client.post(BASE, json={**body, "idempotency_key": "new-disabled"}).status_code == 503
    assert client.post(BASE, json={**body, "settings": {"bit_depth": 16}}).status_code == 409
    cancelled = client.post(f"{BASE}/{operation_id}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["state"] == "succeeded"
    assert client.post(f"{BASE}/{operation_id}/download-access").status_code == 200
    assert client.get(f"{BASE}/{operation_id}").json()["receipt"] == job.receipt.model_dump(
        mode="json"
    )


def test_export_library_requires_authentication_and_starts_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the authenticated account can enumerate its durable export jobs."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-export-key")
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORTS_ENABLED", "true")
    with TestClient(create_app()) as client:
        base = "/api/v1/studio/exports"
        assert client.get(base).status_code == 401
        client.headers["Authorization"] = (
            f"Bearer {create_token('studio-export-owner', _AUTH_SECRET)}"
        )
        response = client.get(base)
        assert response.status_code == 200, response.text
        assert response.json() == {"jobs": [], "next_cursor": None}


@pytest.mark.parametrize(
    "variable,value",
    [
        ("FLUCTARA_STUDIO_EXPORT_FFMPEG", "/unavailable/studio-ffmpeg"),
        ("FLUCTARA_STUDIO_EXPORT_TIMEOUT", "/unavailable/studio-timeout"),
        ("FLUCTARA_STUDIO_EXPORT_FFMPEG", "/usr/bin/false"),
        ("FLUCTARA_STUDIO_EXPORT_FFMPEG", "/usr/bin/true"),
    ],
)
def test_unavailable_codec_refuses_before_quota_and_pcm_remains_available(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    """Actual missing/failing/codec-less executables produce a safe 503 and reserve nothing."""
    body = saved_request(export_client, "generator")
    monkeypatch.setenv(variable, value)
    response = export_client.post(BASE, json={**body, "settings": {"format": "flac"}})
    assert response.status_code == 503
    assert response.json() == {"detail": "Studio export renderer or codec is unavailable"}
    assert export_client.get(BASE).json() == {"jobs": [], "next_cursor": None}
    submitted = export_client.post(BASE, json=body)
    assert submitted.status_code == 202, submitted.text
    assert completed(export_client, submitted.json()["operation_id"]).state == "succeeded"


def test_unavailable_native_timeline_refuses_before_quota(tmp_path: Path) -> None:
    """A genuinely native-absent process cannot admit a timeline it cannot render."""
    backend = Path(__file__).parents[2]
    dependencies = tmp_path / "python-dependencies"
    dependencies.mkdir(mode=0o700)
    for directory in site.getsitepackages():
        for dependency in Path(directory).iterdir():
            if dependency.name.startswith("fluctara_engine") or dependency.suffix == ".pth":
                continue
            destination = dependencies / dependency.name
            if not destination.exists():
                destination.symlink_to(dependency)
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join((str(dependencies), str(backend / "src")))
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    # Mount the genuine product routes/authentication in a fresh interpreter;
    # unrelated pytest plugins and full-application route warmup are outside this probe.
    probe = subprocess.run(
        [
            sys.executable,
            "-S",
            str(Path(__file__).with_name("test_studio_export_native_probe.py")),
            str(tmp_path / "native-absent-runtime"),
        ],
        cwd=backend,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr


def test_linked_generator_refuses_instead_of_omitting_source_audio(
    export_client: TestClient,
) -> None:
    """A saved pointer cannot imply resolved audio, produce a partial mix or reserve quota."""
    response = export_client.post(
        "/api/v1/studio/projects",
        json={
            "idempotency_key": "linked-original",
            "content": {
                "title": "Linked original",
                "settings": {"generator": "binaural", "parameters": {"duration_s": 0.2}},
                "source_refs": [
                    {
                        "schema_version": "fluctara.workspace-reference.v1",
                        "kind": "source",
                        "authority": "soundscape",
                        "id": "linked-source",
                        "version": "1",
                        "sha256": "a" * 64,
                    }
                ],
            },
        },
    )
    assert response.status_code == 201, response.text
    revision = response.json()
    refused = export_client.post(
        BASE,
        json={
            "idempotency_key": "linked-export",
            "project_id": revision["project_id"],
            "revision": revision["revision"],
            "content_sha256": revision["sha256"],
        },
    )
    assert refused.status_code == 422
    assert export_client.get(BASE).json() == {"jobs": [], "next_cursor": None}


def test_account_erasure_fence_refuses_every_product_route_and_preserves_retention(
    export_client: TestClient, tmp_path: Path
) -> None:
    """A still-valid token and completed ticket cannot reactivate retired optional processing."""
    client = export_client
    body = saved_request(client, "generator")
    submitted = client.post(BASE, json=body)
    assert submitted.status_code == 202, submitted.text
    operation_id = submitted.json()["operation_id"]
    job = completed(client, operation_id)
    assert job.receipt is not None
    access = client.post(f"{BASE}/{operation_id}/download-access")
    assert access.status_code == 200
    result = SQLiteBillingRightsAdapter(str(tmp_path / "billing.db")).process(
        RightsOperation.ERASURE, OWNER, "owner-erasure"
    )
    assert result.status == ComponentStatus.RETAINED
    assert client.get(BASE).status_code == 403
    assert client.post(BASE, json=body).status_code == 403
    assert client.get(f"{BASE}/{operation_id}").status_code == 403
    assert client.post(f"{BASE}/{operation_id}/cancel").status_code == 403
    assert client.post(f"{BASE}/{operation_id}/download-access").status_code == 403
    assert (
        client.get(
            f"{BASE}/{operation_id}/download",
            headers={"X-Fluctara-Export-Ticket": access.json()["ticket"]},
        ).status_code
        == 403
    )
    portable = SQLiteBillingRightsAdapter(str(tmp_path / "billing.db")).process(
        RightsOperation.PORTABILITY, OWNER, "retained-original"
    )
    assert portable.status == ComponentStatus.COMPLETED
    assert isinstance(portable.artifact, dict)
    assert (
        portable.artifact["studio_exports"][0]["receipt"]["artifact"]["artifact_sha256"]
        == job.receipt.artifact.artifact_sha256
    )
