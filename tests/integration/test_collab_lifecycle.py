# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Collaboration API contracts
"""Exercise the published collaboration schema and threaded message history."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import collab
from fluctara.middleware.auth import AuthMiddleware
from fluctara.platform.auth import get_auth_secret


@pytest.fixture
def app() -> FastAPI:
    """Expose the native collaboration router with production authentication."""
    application = FastAPI()
    application.add_middleware(AuthMiddleware, secret=get_auth_secret())
    application.include_router(collab.router)
    return application


def test_collaboration_operation_descriptions(client: TestClient) -> None:
    """Publish caller permissions and defaults alongside the HTTP parameters."""
    schema = client.get("/openapi.json").raise_for_status().json()
    paths = schema["paths"]
    for methods in paths.values():
        for operation in methods.values():
            assert operation["description"].strip(), operation["operationId"]
    archive = paths["/api/v1/collab/channels/{channel_id}/archive"]["post"]
    assert "created" in archive["description"]
    preferences = paths["/api/v1/collab/notifications/prefs/{channel_id}"]["get"]
    assert "all notifications" in preferences["description"]


def test_thread_history_preserves_edits_and_pins(client: TestClient) -> None:
    """Read back an edited and pinned reply without including the parent message."""
    base = "/api/v1/collab"
    channel = client.post(f"{base}/channels", json={"name": "Rehearsal"}).raise_for_status().json()
    channel_id = channel["channel_id"]
    messages = f"{base}/messages"
    parent = (
        client.post(messages, json={"channel_id": channel_id, "content": "Start time?"})
        .raise_for_status()
        .json()
    )
    thread = {"thread_id": parent["message_id"]}
    reply = (
        client.post(messages, json={"channel_id": channel_id, "content": "10:00", **thread})
        .raise_for_status()
        .json()
    )
    url = f"{messages}/{reply['message_id']}"
    client.post(f"{url}/pin").raise_for_status()
    client.patch(url, json={"content": "11:00"}).raise_for_status()
    history = f"{base}/channels/{channel_id}/messages"
    [stored] = client.get(history, params=thread).raise_for_status().json()["messages"]
    assert stored["message_id"] == reply["message_id"]
    assert stored["edited"] and stored["pinned"]
    assert stored["content"] == "11:00"
    client.delete(url).raise_for_status()
    assert client.get(history, params=thread).json()["messages"] == []
    assert client.get(history).json()["messages"] == [parent]
