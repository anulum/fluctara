# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Interrupted request bodies
"""Exercise peer disconnects through the mounted HTTP stack and real stores."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Scope

from fluctara.api.v1.privacy import reset_rights_store
from tests.integration.test_studio_exports_api import export_client as export_client
from tests.unit.test_experience_archive import archive_case


async def _interrupt(client: TestClient, path: str, headers: dict[str, str], prefix: bytes) -> None:
    """End a real ASGI exchange before the final request frame, even for a valid prefix."""
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (key.lower().encode(), value.encode())
            for key, value in {**dict(client.headers), **headers}.items()
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    frames: list[Message] = []
    if prefix:
        frames.append({"type": "http.request", "body": prefix, "more_body": True})
    statuses: list[int] = []

    async def receive() -> Message:
        """Keep reporting the closed connection once the prefix has been delivered."""
        return frames.pop() if frames else {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        """Observe the server's internal status even though the peer has gone away."""
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    await client.app(scope, receive, send)
    assert statuses == [499]


@pytest.mark.parametrize("started", [False, True])
async def test_interrupted_consent_never_records_a_choice(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, started: bool
) -> None:
    """A parseable prefix cannot change biometric consent before upload completion."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    path = "/api/v1/privacy/consent"
    payload = b'{"purpose":"PUR-BIOMETRIC","granted":true}'
    headers = {"content-type": "application/json", "content-length": str(len(payload) + 1)}
    try:
        assert client.get(path).json() == []
        await _interrupt(client, path, headers, payload if started else b"")
        assert client.get(path).json() == []
        assert (
            client.post(
                path, content=payload, headers={"content-type": "application/json"}
            ).status_code
            == 200
        )
        assert client.get(path).json()[0]["purpose_id"] == "PUR-BIOMETRIC"
    finally:
        reset_rights_store()


async def test_interrupted_archive_leaves_no_project_and_allows_retry(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Even a signed ZIP needs the final chunk before it can create a revision."""
    payload = archive_case(monkeypatch).raw
    path = "/api/v1/studio/experience-bundles/import"
    projects = "/api/v1/studio/projects"
    headers = {"content-type": "application/zip", "idempotency-key": "interrupted-upload"}
    await _interrupt(export_client, path, {**headers, "transfer-encoding": "chunked"}, payload)
    assert not list((tmp_path / "exports").iterdir())
    assert export_client.get(projects).json() == []
    assert export_client.post(path, content=payload, headers=headers).status_code == 201
    assert len(export_client.get(projects).json()) == 1
