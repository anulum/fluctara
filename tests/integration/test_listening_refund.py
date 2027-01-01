# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — When a prepared session gives its place back
"""A place comes back for a session that did not start, not for a recording already fetched.

The store, the response and the routes are the production ones. The response is also driven
through its ASGI interface, where a test decides at which moment the listener cancels.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message

from fluctara.billing.admitted_file import AdmittedFileResponse
from fluctara.billing.listening_store import ListeningAdmission, ListeningStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.membership import Tier
from fluctara.server import create_app

BASE = "/api/v1/membership/listening"
USER = "refund-listener"
SIZE = 640 * 1024
"""Ten of the 64 KiB blocks in which a file is sent."""


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    """The complete application with its own ledger and render cache."""
    kept = {name: os.environ.get(name) for name in _SETTINGS}
    os.environ["FLUCTARA_BILLING_DB_PATH"] = str(tmp_path / "billing.db")
    os.environ["FLUCTARA_STREAM_CACHE_DIR"] = str(tmp_path)
    try:
        with TestClient(create_app()) as opened:
            opened.headers["Authorization"] = f"Bearer {create_token(USER, get_auth_secret())}"
            yield opened
    finally:
        for name, value in kept.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


_SETTINGS = ("FLUCTARA_BILLING_DB_PATH", "FLUCTARA_STREAM_CACHE_DIR")


def _prepared(client: TestClient, intent: str) -> tuple[str, str]:
    """Prepare and activate a short recording; return its address and its admission."""
    token = client.post(
        "/api/v1/stream/tokens", json={"protocol_id": "power_nap", "duration_s": 4.0}
    ).json()["token"]
    active = client.post(
        "/api/v1/stream/activate", json={"token": token, "intent_id": intent}
    ).json()
    return active["url"], active["admission_id"]


def _cancel(client: TestClient, admission: str) -> bool:
    """Ask for the place back and check it against the allowance of the week."""
    before = client.get(BASE).json()["usage"]["used"]
    cancelled = bool(client.post(f"{BASE}/admissions/{admission}/cancel").json()["cancelled"])
    assert client.get(BASE).json()["usage"]["used"] == before - int(cancelled)
    return cancelled


def test_a_recording_that_was_fetched_keeps_its_place(client: TestClient) -> None:
    """Neither one request nor many small ones get the audio for nothing."""
    url, admission = _prepared(client, "whole")
    audio = client.get(url)
    assert audio.status_code == 200
    assert not _cancel(client, admission)

    size = len(audio.content)
    url, admission = _prepared(client, "pieces")
    step = size // 8
    for piece in range(4):
        reply = client.get(url, headers={"Range": f"bytes={piece * step}-{(piece + 1) * step - 1}"})
        assert reply.status_code == 206
        assert reply.content == audio.content[piece * step : (piece + 1) * step]
    assert client.get(url, headers={"Range": f"bytes={4 * step}-"}).status_code == 206
    assert not _cancel(client, admission)

    url, admission = _prepared(client, "ranges")
    several = client.get(url, headers={"Range": "bytes=0-1,4-5"})
    assert (several.status_code, several.content) == (200, audio.content)
    assert not _cancel(client, admission)


def test_a_session_that_did_not_start_gives_its_place_back(client: TestClient) -> None:
    """A browser reads the head of a file, and some of it ahead, before playback can fail."""
    url, admission = _prepared(client, "blocked")
    head = client.get(url, headers={"Range": "bytes=0-1"})
    size = int(head.headers["content-range"].rpartition("/")[2])
    ahead = client.get(url, headers={"Range": f"bytes=0-{size * 2 // 5}"})
    assert ahead.status_code == 206
    for _ in range(20):
        # Words of a refusal are no audio, however often they are sent.
        assert client.get(url, headers={"Range": f"bytes={size}-"}).status_code == 416
    assert _cancel(client, admission)
    assert client.get(url).status_code == 403


def _admitted(store: ListeningStore) -> ListeningAdmission:
    """Reserve one place for a session of a minute."""
    return store.admit(USER, "intent", "plan:focus", 60.0, Tier.FREE, datetime.now(UTC))


@pytest.mark.parametrize("leaves", [True, False], ids=["client-leaves", "client-stays"])
async def test_a_cancelled_preparation_is_not_sent_to_its_end(tmp_path: Path, leaves: bool) -> None:
    """The place comes back during the transfer, so the rest of the file stays here."""
    path = tmp_path / "audio.wav"
    path.write_bytes(bytes(SIZE))
    sent = 0
    with closing(ListeningStore(str(tmp_path / "billing.db"))) as store:
        admission = _admitted(store)

        async def send(message: Message) -> None:
            nonlocal sent
            sent += len(message.get("body", b""))
            if sent == SIZE // 5:
                assert store.cancel(admission.admission_id, USER)

        arrived: list[Message] = [{"type": "http.disconnect"}, {"type": "http.request"}]

        async def receive() -> Message:
            # Nothing arrives during the transfer, nor later from a client that stays.
            if sent < SIZE // 5 or not leaves:
                await asyncio.Future()
            return arrived.pop()

        response = AdmittedFileResponse(
            path,
            serve=partial(store.serve, admission.admission_id, USER),
            media_type="audio/wav",
        )
        scope = {
            "type": "http",
            "method": "GET",
            "headers": [],
            "extensions": {"http.response.pathsend": {}},
        }
        await response(scope, receive, send)
        assert sent == SIZE // 5


@pytest.mark.parametrize(("beyond", "back"), [(0, True), (1, False)], ids=["below", "half"])
async def test_the_last_byte_before_half_decides(tmp_path: Path, beyond: int, back: bool) -> None:
    """A file of many blocks is recorded in larger steps, yet each byte counts once."""
    size = 2_880_044
    path = tmp_path / "audio.wav"
    path.write_bytes(bytes(size))
    sent = 0

    async def send(message: Message) -> None:
        nonlocal sent
        sent += len(message.get("body", b""))

    async def receive() -> Message:
        return await asyncio.Future()

    with closing(ListeningStore(str(tmp_path / "billing.db"))) as store:
        admission = _admitted(store)
        response = AdmittedFileResponse(
            path,
            serve=partial(store.serve, admission.admission_id, USER),
            media_type="audio/wav",
        )
        last = size // 2 - 2 + beyond
        header = (b"range", f"bytes=0-{last}".encode())
        await response({"type": "http", "method": "GET", "headers": [header]}, receive, send)
        assert sent == last + 1
        assert store.cancel(admission.admission_id, USER) is back


def test_ambient_audio_that_was_served_keeps_its_place(tmp_path: Path) -> None:
    """The chunks of an ambient bed are metered in seconds and count in the same way."""
    with closing(ListeningStore(str(tmp_path / "billing.db"))) as store:
        admission = _admitted(store)
        for _ in range(3):
            assert store.meter_listening_chunk(admission.admission_id, USER, chunk_seconds=10.0)
        assert not store.cancel(admission.admission_id, USER)
        assert store.usage(USER, Tier.FREE, datetime.now(UTC)).used == 1
        assert store.serve("unknown", USER, 1, 10) is None


def test_exactly_half_of_a_file_uses_the_place(tmp_path: Path) -> None:
    """Ten blocks of 64 KiB are half of twenty; added up as fractions they are a little less."""
    block = 64 * 1024
    with closing(ListeningStore(str(tmp_path / "billing.db"))) as store:
        admission = _admitted(store)
        used = [store.serve(admission.admission_id, USER, block, 20 * block) for _ in range(10)]
        assert used == [False] * 9 + [True]
        assert not store.cancel(admission.admission_id, USER)
