# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Collab message window tests
"""Channel history and search over a busy workspace (``/api/v1/collab``).

``get_messages`` used to look at the newest ``limit × 5`` messages of the whole workspace before
keeping the channel's own, and search at the newest 500 messages and 200 channels, so a quiet
channel in a busy workspace showed fewer messages than it held, or none. The channel list,
presence and typing likewise read only the newest 200 channels, presences or typing marks.
These tests fill the workspace past those windows through the store's public methods and read
through the routes.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.collab.orm_workspace import ORMCollabWorkspace
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _session() -> Iterator[Any]:
    db = _Session()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _session
_BASE = "/api/v1/collab"


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_engine)
    Base.metadata.create_all(bind=_engine)
    yield


@pytest.fixture
def store() -> Iterator[ORMCollabWorkspace]:
    """The workspace store on the test database, to fill it faster than through the routes."""
    db = _Session()
    try:
        yield ORMCollabWorkspace(db=db)
    finally:
        db.close()


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _contents(response: Any, key: str) -> list[str]:
    assert response.status_code == 200, response.text
    return [m["content"] for m in response.json()[key]]


def test_a_quiet_channel_returns_every_message_in_a_busy_workspace(
    store: ORMCollabWorkspace,
) -> None:
    """A quiet channel returns every message in a busy workspace."""
    quiet = store.create_channel("quiet", "private", "owner")["channel_id"]
    for i in range(3):
        store.send_message(quiet, "owner", f"quiet {i}")
    busy = store.create_channel("busy", "public", "owner")["channel_id"]
    for i in range(300):
        store.send_message(busy, "owner", f"busy {i}")

    owner = _as("owner")

    assert _contents(owner.get(f"{_BASE}/channels/{quiet}/messages"), "messages") == [
        "quiet 2",
        "quiet 1",
        "quiet 0",
    ]
    assert _contents(
        owner.get(f"{_BASE}/channels/{busy}/messages", params={"limit": 2}), "messages"
    ) == ["busy 299", "busy 298"]
    assert _as("outsider").get(f"{_BASE}/channels/{quiet}/messages").json() == {"messages": []}


def test_search_finds_a_match_in_an_old_channel_behind_many_others(
    store: ORMCollabWorkspace,
) -> None:
    """Search finds a match in an old channel behind many others."""
    old = store.create_channel("old", "private", "owner")["channel_id"]
    store.send_message(old, "owner", "the needle is here")
    for i in range(205):
        store.create_channel(f"filler {i}", "public", "someone")
    filler = store.create_channel("chatter", "public", "owner")["channel_id"]
    for i in range(510):
        store.send_message(filler, "owner", f"chatter {i}")

    assert _contents(
        _as("owner").get(f"{_BASE}/search", params={"query": "NEEDLE"}), "results"
    ) == ["the needle is here"]
    assert _as("outsider").get(f"{_BASE}/search", params={"query": "needle"}).json() == {
        "results": []
    }
    newest = _as("outsider").get(f"{_BASE}/search", params={"query": "chatter", "limit": 3})
    assert _contents(newest, "results") == ["chatter 509", "chatter 508", "chatter 507"]


def test_an_old_shared_channel_still_lists_and_shows_presence(
    store: ORMCollabWorkspace,
) -> None:
    """Past 200 newer channels and presences, an old shared channel still lists and links peers."""
    old = store.create_channel("old", "private", "owner")["channel_id"]
    assert store.invite_member(old, "peer", "owner") is not None
    assert store.join_channel(old, "peer") is not None
    store.update_presence("peer", "online")
    for i in range(205):
        store.create_channel(f"filler {i}", "public", "someone")
        store.update_presence(f"filler-user-{i}", "away")

    owner = _as("owner")
    listed = owner.get(f"{_BASE}/channels")
    assert listed.status_code == 200
    assert [c["channel_id"] for c in listed.json()["channels"]] == [old]
    peer = owner.get(f"{_BASE}/presence", params={"user_id": "peer"})
    assert (peer.json()["user_id"], peer.json()["status"]) == ("peer", "online")
    everyone = owner.get(f"{_BASE}/presence").json()["presence"]
    assert [(p["user_id"], p["status"]) for p in everyone] == [("peer", "online")]
    stranger = _as("stranger").get(f"{_BASE}/presence", params={"user_id": "peer"}).json()
    assert stranger["status"] == "offline"


def test_typing_in_a_channel_is_seen_behind_many_other_typing_marks(
    store: ORMCollabWorkspace,
) -> None:
    """A typing mark is seen even when more than 200 newer marks sit in other channels."""
    quiet = store.create_channel("quiet", "private", "owner")["channel_id"]
    store.set_typing(quiet, "owner")
    busy = store.create_channel("busy", "public", "someone")["channel_id"]
    for i in range(205):
        store.set_typing(busy, f"typist-{i}")

    typing = _as("owner").get(f"{_BASE}/channels/{quiet}/typing")
    assert typing.status_code == 200
    assert [t["user_id"] for t in typing.json()["users"]] == ["owner"]


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/channels/any/messages", {"limit": 0}),
        ("/channels/any/messages", {"limit": 201}),
        ("/search", {"query": "x", "limit": 0}),
        ("/search", {"query": "x", "limit": 101}),
    ],
)
def test_a_limit_outside_its_bounds_is_refused(
    path: str, params: dict[str, str | int | float | bool | None]
) -> None:
    """A limit outside its bounds is refused."""
    assert _as("owner").get(f"{_BASE}{path}", params=params).status_code == 422
