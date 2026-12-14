# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mounted Studio export refusal and retained-data boundaries
"""Exercise real account capacity, custody failures and queued original replay through HTTP."""

import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.billing.resource_ledger import ResourceIntent
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.middleware.quota_manager import RESOURCE_QUOTAS
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.studio import export_download
from fluctara.studio.export_custody import seal_export_receipt
from fluctara.studio.export_lifecycle import open_studio_export_stores
from tests.integration.test_studio_exports_api import BASE, OWNER, completed, saved_request
from tests.integration.test_studio_exports_api import export_client as export_client


def test_shared_export_capacity_refuses_new_job_without_changing_original_reservation(
    export_client: TestClient,
) -> None:
    """Another real product reservation consumes the same account export allowance."""
    body = saved_request(export_client, "generator")
    assert export_client.get(BASE).status_code == 200
    app = export_client.app
    assert isinstance(app, FastAPI)
    stores = open_studio_export_stores(app)
    now = int(time.time())
    start, end = stores.ledger.technical_window(OWNER, now=now)
    quota = RESOURCE_QUOTAS["free"]["exports"]
    original = stores.ledger.reserve(
        ResourceIntent(
            OWNER,
            "other-real-export",
            "exports",
            "a" * 64,
            "technical-capacity.v1",
            "FREE",
            start,
            end,
            quota,
            units=quota,
        ),
        now=now,
    )
    refusal = export_client.post(BASE, json=body)
    assert refusal.status_code == 429
    assert refusal.json() == {"detail": "Studio export capacity is exhausted"}
    assert export_client.get(BASE).json() == {"jobs": [], "next_cursor": None}
    assert stores.ledger.get(OWNER, original.operation_id) == original
    assert stores.ledger.usage(OWNER, "exports", now=now).reserved == quota


@pytest.mark.parametrize(
    "fault", ["ciphertext-budget", "missing-key", "invalid-config", "open-directory"]
)
def test_actual_storage_and_configuration_refuse_before_reserving_work(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fault: str
) -> None:
    """Real budget, key, configured bound and private-directory failures never admit fake output."""
    body = saved_request(export_client, "generator")
    expected = "Studio export custody is unavailable"
    if fault == "ciphertext-budget":
        monkeypatch.setenv("FLUCTARA_RESOURCE_STORAGE_BYTES", "44")
    elif fault == "missing-key":
        monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    elif fault == "invalid-config":
        monkeypatch.setenv("FLUCTARA_STUDIO_EXPORTS_ENABLED", "perhaps")
        expected = "Studio export execution configuration is unavailable"
    else:
        (tmp_path / "exports").mkdir(mode=0o755)
        (tmp_path / "exports").chmod(0o755)
        expected = "Studio export execution storage is unavailable"
    refusal = export_client.post(BASE, json=body)
    assert refusal.status_code == 503
    assert refusal.json() == {"detail": expected}
    assert export_client.get(BASE).json() == {"jobs": [], "next_cursor": None}
    app = export_client.app
    assert isinstance(app, FastAPI)
    stores = open_studio_export_stores(app)
    assert stores.ledger.operations(OWNER, "exports")[0] == []


def test_queued_replay_keeps_original_job_and_refuses_premature_file_permission(
    export_client: TestClient, tmp_path: Path
) -> None:
    """An incompatible kernel lease keeps the original queued retry without a file ticket."""
    body = saved_request(export_client, "generator")
    with resource_worker_guard(str(tmp_path / "billing.db") + ".studio-export", exclusive=True):
        first = export_client.post(BASE, json=body)
        assert first.status_code == 202, first.text
        operation = first.json()["operation_id"]
        assert first.json()["state"] == "queued"
        replay = export_client.post(BASE, json=body)
        assert replay.status_code == 202 and replay.json()["operation_id"] == operation
        assert export_client.post(f"{BASE}/{operation}/download-access").status_code == 409
        assert (
            export_client.get(
                f"{BASE}/{operation}/download", headers={"X-Fluctara-Export-Ticket": "0" * 32}
            ).status_code
            == 409
        )
        cancelled = export_client.post(f"{BASE}/{operation}/cancel")
        assert cancelled.status_code == 200 and cancelled.json()["state"] == "cancelled"
        assert export_client.get(BASE).json()["jobs"][0]["operation_id"] == operation


def test_completed_provenance_mismatch_refuses_delivery_without_altering_original_bytes(
    export_client: TestClient, tmp_path: Path
) -> None:
    """Published bytes must match completed metadata, including its correctly signed ticket."""
    body = saved_request(export_client, "generator")
    response = export_client.post(BASE, json=body)
    assert response.status_code == 202, response.text
    operation = response.json()["operation_id"]
    job = completed(export_client, operation)
    assert job.receipt is not None
    app = export_client.app
    assert isinstance(app, FastAPI)
    stores = open_studio_export_stores(app)
    original = stores.results.read(OWNER, operation)
    altered = job.receipt.model_copy(
        update={
            "artifact": job.receipt.artifact.model_copy(update={"artifact_sha256": "0" * 64}),
        }
    )
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        cipher = db.execute(
            "SELECT receipt FROM studio_export_jobs WHERE operation_id=?", (operation,)
        ).fetchone()[0]
        db.execute(
            "UPDATE studio_export_jobs SET receipt=? WHERE operation_id=?",
            (seal_export_receipt(OWNER, operation, altered), operation),
        )
        db.execute(
            "UPDATE resource_operations SET artifact_sha256=? WHERE operation_id=?",
            ("0" * 64, operation),
        )
    try:
        ticket = export_client.post(f"{BASE}/{operation}/download-access")
        assert ticket.status_code == 200, ticket.text
        refused = export_client.get(
            f"{BASE}/{operation}/download",
            headers={"X-Fluctara-Export-Ticket": ticket.json()["ticket"]},
        )
        assert refused.status_code == 503
        assert refused.json() == {"detail": "Studio export custody is unavailable"}
        assert stores.results.read(OWNER, operation) == original
        assert stores.ledger.usage(OWNER, "exports", now=int(time.time())).succeeded == 1
    finally:
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            db.execute(
                "UPDATE studio_export_jobs SET receipt=? WHERE operation_id=?", (cipher, operation)
            )
            db.execute(
                "UPDATE resource_operations SET artifact_sha256=? WHERE operation_id=?",
                (original[0].sha256, operation),
            )
    assert completed(export_client, operation) == job


def test_actual_signing_key_change_refuses_permission_with_fixed_error_and_retains_file(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real signature that cannot be verified must never become usable download permission."""
    body = saved_request(export_client, "generator")
    submitted = export_client.post(BASE, json=body)
    assert submitted.status_code == 202, submitted.text
    operation = submitted.json()["operation_id"]
    before = completed(export_client, operation)
    assert before.receipt is not None
    app = export_client.app
    assert isinstance(app, FastAPI)
    stores = open_studio_export_stores(app)
    retained = stores.results.read(OWNER, operation)
    original_authorization = export_client.headers["Authorization"]
    original_sign = create_token

    def rotate_after_actual_signature(
        user_id: str,
        secret: str,
        ttl_s: int = 86400,
        token_type: str = "access",
        security_epoch: int = 0,
    ) -> str:
        """Sign through the real token owner before injecting the configured key transition."""
        token = original_sign(user_id, secret, ttl_s, token_type, security_epoch)
        transition.setenv("FLUCTARA_AUTH_SECRET", "synthetic-studio-rotated-signing-secret")
        return token

    try:
        with monkeypatch.context() as transition:
            for name in (
                "FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY",
                "FLUCTARA_TOKEN_SIGNING_KID",
                "FLUCTARA_TOKEN_VERIFY_KEYS",
            ):
                transition.delenv(name, raising=False)
            transition.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", "true")
            export_client.headers["Authorization"] = "Bearer " + create_token(
                OWNER, get_auth_secret()
            )
            transition.setattr(export_download, "create_token", rotate_after_actual_signature)
            refused = export_client.post(f"{BASE}/{operation}/download-access")
            assert refused.status_code == 500
            assert refused.json() == {"detail": "Studio export request could not be completed"}
    finally:
        export_client.headers["Authorization"] = original_authorization
    assert stores.results.read(OWNER, operation) == retained
    assert stores.ledger.usage(OWNER, "exports", now=int(time.time())).succeeded == 1
