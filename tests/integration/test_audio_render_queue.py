# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable audio render queue HTTP integration
"""Exercise the render queue through the real application, native audio and processes.

Renders use the actual native noise generator. Where a test must hold a render
open, an observation wrapper waits at a gate and then calls the unmodified
native implementation, so every byte, ledger transition and HTTP status comes
from production code.
"""

import hashlib
import io
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import wave
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest
import uvicorn
from fastapi import APIRouter, FastAPI
from fastapi.responses import Response
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.api.v1.audio import NoiseRequest
from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import (
    RenderedStreamResponse,
    estimated_output_bytes,
    register_render_route,
)
from fluctara.audio import generator_streams
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_queue import ResourceQueue, request_digest
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import create_app
from tests.unit._perf_budget import perf_budget

if TYPE_CHECKING:
    from httpx2 import Response as Answer

KEY = "synthetic-render-queue-key"
SECRET = "synthetic-render-queue-auth-secret-with-enough-entropy"
BODY = {"duration_s": 0.2, "sample_rate": 8000}


class NoiseGate:
    """Count and optionally hold entry into the unmodified noise render."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Install the observation wrapper around the real implementation."""
        self.open = threading.Event()
        self.open.set()
        self.entered = threading.Event()
        self.calls = 0
        original = generator_streams.noise_stream

        def observed(**arguments: Any) -> PcmWavStream:
            """Record entry, wait at the gate, then run the real render."""
            self.calls += 1
            self.entered.set()
            assert self.open.wait(60), "render gate was never opened"
            return original(**arguments)

        monkeypatch.setattr(generator_streams, "noise_stream", observed)


def _token(owner: str = "audio-owner") -> str:
    """Sign a real bearer token for the synthetic account."""
    return create_token(owner, SECRET)


def _until(predicate: Callable[[], bool], timeout: float = 30.0) -> None:
    """Poll real state until it holds, failing after the timeout."""
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "state was not reached in time"
        time.sleep(0.05)


def _finished(client: TestClient, key: str) -> Answer:
    """Send the request and, as a client does, repeat it with its key while the server says 202."""
    deadline = time.monotonic() + 30.0
    while True:
        answer = client.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": key})
        if answer.status_code != 202:
            return answer
        assert time.monotonic() < deadline, answer.text


def _status(path: Path, operation_id: str) -> str:
    """Read one operation status directly from the billing database."""
    with closing(sqlite3.connect(path)) as db, db:
        row = db.execute(
            "SELECT status FROM resource_operations WHERE operation_id=?", (operation_id,)
        ).fetchone()
    return str(row[0])


def _queue_stored_request(database: Path, intent: str, document: dict[str, Any]) -> str:
    """Reserve and enqueue one stored request directly through the real stores."""
    ledger, queue = ResourceLedger(str(database)), ResourceQueue(str(database))
    try:
        now = int(time.time())
        start, end = ledger.technical_window("audio-owner", now=now)
        operation = ledger.reserve(
            ResourceIntent(
                "audio-owner",
                intent,
                "audio_generations",
                request_digest(document),
                "technical-capacity.v1",
                "FREE",
                start,
                end,
                100,
            ),
            now=now,
            within=queue.admission(document),
        )
    finally:
        queue.close()
        ledger.close()
    return operation.operation_id


_STREAM_BLOCK = bytes(range(256)) * 1024  # 256 KiB


def _streamed_size(req: NoiseRequest) -> int:
    """Return the exact size of the streamed test generator's output."""
    return int(req.duration_s * 10) * len(_STREAM_BLOCK)


def _streams_blocks(req: NoiseRequest) -> RenderedStreamResponse:
    """Stream whole 256 KiB blocks, one per tenth of a requested second."""
    blocks = int(req.duration_s * 10)
    return RenderedStreamResponse(
        iter([_STREAM_BLOCK] * blocks),
        media_type="application/octet-stream",
        content_length=blocks * len(_STREAM_BLOCK),
        headers={"Content-Disposition": "attachment; filename=streamed.bin"},
    )


def _answers_without_content(req: NoiseRequest) -> Response:
    """Break the generator contract with a successful-looking empty 204 answer."""
    return Response(status_code=204)


def _answers_without_media_type(req: NoiseRequest) -> Response:
    """Break the generator contract with bytes that declare no media type."""
    return Response(b"RIFF")


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure isolated billing storage, encryption, signed auth and one render worker."""
    database = tmp_path / "billing.db"
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(database))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", SECRET)
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_WORKERS", "1")
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", "1")
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_SHUTDOWN_SECONDS", "10")
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    return database


@pytest.fixture(scope="module")
def queue_app() -> FastAPI:
    """Register the real API with this module's declared signing configuration.

    Returns
    -------
    FastAPI
        Application whose immutable routes and signing key belong to these
        HTTP journeys; each lifespan still opens fresh isolated queue stores.
    """
    with pytest.MonkeyPatch.context() as configuration:
        configuration.setenv("FLUCTARA_AUTH_SECRET", SECRET)
        return create_app()


@pytest.fixture
def client(queue_app: FastAPI, env: Path) -> Iterator[TestClient]:
    """Serve real queued admission with fresh middleware and isolated stores.

    Route registration is immutable, but rate and quota middleware own request
    counters. Rebuild that actual stack for each lifespan, preserving the
    original fresh-application isolation and unchanged limiter configuration.
    """
    assert not hasattr(queue_app.state, "resource_stores")
    queue_app.middleware_stack = None
    with TestClient(queue_app) as value:
        assert queue_app.state.render_queue_lifespan is True
        value.headers["Authorization"] = f"Bearer {_token()}"
        yield value
    assert queue_app.state.render_queue_lifespan is False
    assert not hasattr(queue_app.state, "resource_stores")


def test_saturated_worker_queues_new_work_while_other_routes_stay_responsive(
    client: TestClient, env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A held render queues later work; results, usage, listening and replay still answer."""
    gate = NoiseGate(monkeypatch)
    done = _finished(client, "done")
    assert done.status_code == 200, done.text
    gate.open.clear()
    gate.entered.clear()
    slow = client.post(
        "/api/v1/audio/noise", json={**BODY, "seed": 1}, headers={"Idempotency-Key": "slow"}
    )
    assert slow.status_code == 202, slow.text
    assert gate.entered.wait(10)
    slow_id = slow.headers["x-fluctara-operation-id"]
    queued = client.post(
        "/api/v1/audio/noise", json={**BODY, "seed": 2}, headers={"Idempotency-Key": "next"}
    )
    assert queued.status_code == 202, queued.text
    assert queued.json()["state"] == "queued" and queued.json()["queued_ahead"] == 0
    assert queued.headers["x-fluctara-operation-state"] == "queued"
    queued_id = queued.headers["x-fluctara-operation-id"]

    started = time.monotonic()
    result = client.get(
        f"/api/v1/audio/operations/{done.headers['x-fluctara-operation-id']}/result"
    )
    replay = client.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "done"})
    usage = client.get("/api/v1/audio/usage").json()
    listening = client.get("/api/v1/membership/listening")
    listed = client.get("/api/v1/audio/operations").json()["operations"]
    refused = client.post(f"/api/v1/audio/operations/{queued_id}/reconcile")
    assert time.monotonic() - started < 5, "saturated renders blocked unrelated requests"
    assert result.status_code == 200 and result.content == done.content
    assert replay.status_code == 200 and replay.content == done.content
    assert (usage["running"], usage["reserved"], usage["completed"]) == (1, 1, 1)
    assert listening.status_code == 200
    assert {row["operation_id"]: row["state"] for row in listed} == {
        done.headers["x-fluctara-operation-id"]: "completed",
        slow_id: "running",
        queued_id: "queued",
    }
    assert refused.status_code == 409 and refused.headers["retry-after"] == "2"
    assert _status(env, queued_id) == "reserved"

    threading.Timer(0.5, gate.open.set).start()
    followed = client.get(f"/api/v1/audio/operations/{slow_id}", params={"wait": 25})
    assert followed.status_code == 200 and followed.json()["state"] == "completed"
    _until(lambda: _status(env, queued_id) == "succeeded")
    for identifier in (slow_id, queued_id):
        audio = client.get(f"/api/v1/audio/operations/{identifier}/result")
        with wave.open(io.BytesIO(audio.content)) as wav:
            assert (wav.getnchannels(), wav.getframerate(), wav.getnframes()) == (2, 8000, 1600)
    assert gate.calls == 3
    assert client.get("/api/v1/audio/usage").json()["completed"] == 3


def test_client_disconnect_does_not_cancel_the_admitted_render(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real TCP client that gives up mid-wait leaves one render that completes and replays."""
    gate = NoiseGate(monkeypatch)
    gate.open.clear()
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", "20")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    headers = {"Authorization": f"Bearer {_token()}", "Idempotency-Key": "disconnect"}
    try:
        _until(lambda: server.started, 30)
        with pytest.raises(httpx.ReadTimeout):
            httpx.post(f"{base}/api/v1/audio/noise", json=BODY, headers=headers, timeout=1.5)
        assert gate.entered.wait(10)
        with closing(sqlite3.connect(env)) as db, db:
            [(operation_id, status)] = db.execute(
                "SELECT operation_id, status FROM resource_operations"
            ).fetchall()
        assert status == "started"
        gate.open.set()
        _until(lambda: _status(env, operation_id) == "succeeded")
        replay = httpx.post(f"{base}/api/v1/audio/noise", json=BODY, headers=headers, timeout=30)
        assert replay.status_code == 200 and replay.content.startswith(b"RIFF")
        assert replay.headers["x-fluctara-operation-id"] == operation_id
    finally:
        gate.open.set()
        server.should_exit = True
        thread.join(30)
    assert gate.calls == 1


def test_queued_work_resumes_after_restart_without_another_request(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Work queued while recovery held the guard runs when the next application starts."""
    gate = NoiseGate(monkeypatch)
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", "0")
    headers = {"Authorization": f"Bearer {_token()}", "Idempotency-Key": "restart"}
    with resource_worker_guard(str(env), exclusive=True):
        with TestClient(create_app()) as first:
            accepted = first.post("/api/v1/audio/noise", json=BODY, headers=headers)
            assert accepted.status_code == 202, accepted.text
            assert accepted.json()["state"] == "queued"
            time.sleep(0.5)
        operation_id = accepted.headers["x-fluctara-operation-id"]
        assert _status(env, operation_id) == "reserved" and gate.calls == 0
    with TestClient(create_app()) as second:
        second.headers["Authorization"] = headers["Authorization"]
        _until(lambda: _status(env, operation_id) == "succeeded")
        status = second.get(f"/api/v1/audio/operations/{operation_id}").json()
        assert status["state"] == "completed" and status["failure"] is None
        audio = second.get(f"/api/v1/audio/operations/{operation_id}/result")
        assert audio.status_code == 200 and audio.content.startswith(b"RIFF")
        assert second.get("/api/v1/audio/usage").json()["completed"] == 1
    assert gate.calls == 1


@pytest.mark.timeout(perf_budget(120.0))
def test_killed_server_process_leaves_running_work_for_explicit_recovery(
    queue_app: FastAPI, env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A killed application's render is never repeated; recovery releases it, new work renders.

    This process starts its application lifespan only after the child is gone,
    so no second dispatcher can claim the child's work while it is reserved.
    Immutable route registration is shared; stores and dispatchers are started
    afresh against the durable database after the actual child was killed.
    """
    gate = NoiseGate(monkeypatch)
    # Startup logs can precede the render. A dedicated socket keeps the signal separate
    # and bounds the wait even if the child never writes a line.
    receiver, sender = socket.socketpair()
    with receiver, sender:
        child = subprocess.Popen(
            [
                sys.executable,
                "-c",
                """
import json, os, sys, time
from fastapi.testclient import TestClient
from fluctara.audio import generator_streams
from fluctara.platform.auth import create_token
from fluctara.server import create_app
def held(**arguments):
    os.write(int(sys.argv[3]), b"R")
    time.sleep(120)
generator_streams.noise_stream = held
with TestClient(create_app()) as app:
    app.headers['Authorization'] = 'Bearer ' + create_token('audio-owner', sys.argv[1])
    body = json.loads(sys.argv[2])
    app.post('/api/v1/audio/noise', json=body, headers={'Idempotency-Key': 'killed'})
    time.sleep(120)
""",
                SECRET,
                json.dumps(BODY),
                str(sender.fileno()),
            ],
            pass_fds=(sender.fileno(),),
            env={**os.environ, "FLUCTARA_AUDIO_RENDER_WAIT_SECONDS": "0"},
        )
        sender.close()
        try:
            receiver.settimeout(perf_budget(90.0))
            assert receiver.recv(1) == b"R", "server exited before rendering"
        finally:
            child.kill()
            child.wait(timeout=30)
    assert child.returncode == -signal.SIGKILL
    headers = {"Idempotency-Key": "killed"}
    assert not hasattr(queue_app.state, "resource_stores")
    queue_app.middleware_stack = None
    with TestClient(queue_app) as client:
        assert queue_app.state.render_queue_lifespan is True
        client.headers["Authorization"] = f"Bearer {_token()}"
        running = client.post("/api/v1/audio/noise", json=BODY, headers=headers)
        assert running.status_code == 202 and running.json()["state"] == "running"
        operation_id = running.headers["x-fluctara-operation-id"]
        recovered = client.post(f"/api/v1/audio/operations/{operation_id}/reconcile")
        assert recovered.status_code == 200 and recovered.json()["state"] == "released"
        ended = client.post("/api/v1/audio/noise", json=BODY, headers=headers)
        assert ended.status_code == 409
        assert ended.headers["x-fluctara-operation-state"] == "released"
        fresh = client.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "fresh"})
        assert fresh.status_code == 200 and fresh.content.startswith(b"RIFF")
        assert client.get("/api/v1/audio/usage").json()["completed"] == 1
    assert queue_app.state.render_queue_lifespan is False
    assert not hasattr(queue_app.state, "resource_stores")
    assert gate.calls == 1


def test_other_accounts_cannot_observe_follow_or_recover_queued_work(
    client: TestClient, env: Path
) -> None:
    """Foreign status, result and recovery are 404; the same intent is a separate operation."""
    with resource_worker_guard(str(env), exclusive=True):
        accepted = client.post(
            "/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "shared-intent"}
        )
        assert accepted.status_code == 202 and accepted.json()["state"] == "queued"
        operation_id = accepted.headers["x-fluctara-operation-id"]
        intruder = {"Authorization": f"Bearer {_token('intruder')}"}
        for response in (
            client.get(f"/api/v1/audio/operations/{operation_id}", headers=intruder),
            client.get(f"/api/v1/audio/operations/{operation_id}?wait=1", headers=intruder),
            client.get(f"/api/v1/audio/operations/{operation_id}/result", headers=intruder),
            client.post(f"/api/v1/audio/operations/{operation_id}/reconcile", headers=intruder),
        ):
            assert response.status_code == 404, response.text
        own = client.post(
            "/api/v1/audio/noise",
            json=BODY,
            headers={**intruder, "Idempotency-Key": "shared-intent"},
        )
        assert own.status_code == 202
        assert own.headers["x-fluctara-operation-id"] != operation_id
        assert own.json()["queued_ahead"] == 1
    _until(lambda: _status(env, operation_id) == "succeeded")


def test_confirmed_failure_reports_reason_to_waiter_status_and_replay(
    client: TestClient, env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The waiting request, operation status and replay all carry the recorded failure."""
    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)
    headers = {"Idempotency-Key": "missing-model"}
    first = client.post("/api/v1/audio/generative", json=BODY, headers=headers)
    assert first.status_code == 503, first.text
    assert first.json() == {"detail": "Generative model is not configured"}
    assert first.headers["x-fluctara-operation-state"] == "released"
    assert first.headers["x-fluctara-failure-recorded"] == "true"
    operation_id = first.headers["x-fluctara-operation-id"]
    status = client.get(f"/api/v1/audio/operations/{operation_id}").json()
    assert status["state"] == "released"
    assert status["failure"] == {"status": 503, "detail": "Generative model is not configured"}
    replay = client.post("/api/v1/audio/generative", json=BODY, headers=headers)
    assert replay.status_code == 409
    assert replay.json() == {"detail": "Generative model is not configured"}
    assert replay.headers["x-fluctara-failure-recorded"] == "true"
    unrecorded = client.post(
        f"/api/v1/audio/operations/{operation_id}/reconcile"
    )  # Already released: recovery is a no-op read of the terminal receipt.
    assert unrecorded.status_code == 200 and unrecorded.json()["state"] == "released"
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_published_unsettled_replay_is_delivered_without_requeue(
    client: TestClient, env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crash after publication before settlement is settled by replay, never re-rendered."""
    gate = NoiseGate(monkeypatch)
    headers = {"Idempotency-Key": "unsettled"}
    rendered = _finished(client, "unsettled")
    assert rendered.status_code == 200, rendered.text
    operation_id = rendered.headers["x-fluctara-operation-id"]
    with closing(sqlite3.connect(env)) as db, db:
        db.execute(
            "UPDATE resource_operations SET status='started',artifact=NULL,artifact_sha256=NULL"
        )
    replay = client.post("/api/v1/audio/noise", json=BODY, headers=headers)
    assert replay.status_code == 200 and replay.content == rendered.content
    assert _status(env, operation_id) == "succeeded" and gate.calls == 1
    with closing(sqlite3.connect(env)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_queue").fetchone() == (1,)
        assert db.execute(
            "SELECT COUNT(*) FROM resource_queue WHERE request IS NOT NULL"
        ).fetchone() == (0,)


def test_reservation_without_stored_request_waits_until_replay_or_recovery(
    client: TestClient, env: Path
) -> None:
    """Pre-queue reservations read as waiting; replay queues them, recovery can release them."""
    canonical: dict[str, Any] = {
        "schema": "audio-render.v1",
        "path": "/api/v1/audio/noise",
        "body": NoiseRequest.model_validate(BODY).model_dump(mode="json"),
    }
    ledger = ResourceLedger(str(env))
    try:
        now = int(time.time())
        start, end = ledger.technical_window("audio-owner", now=now)
        legacy = [
            ledger.reserve(
                ResourceIntent(
                    "audio-owner",
                    intent,
                    "audio_generations",
                    request_digest(canonical),
                    "technical-capacity.v1",
                    "FREE",
                    start,
                    end,
                    100,
                ),
                now=now,
            )
            for intent in ("legacy-replayed", "legacy-recovered")
        ]
    finally:
        ledger.close()
    for row in legacy:
        status = client.get(f"/api/v1/audio/operations/{row.operation_id}").json()
        assert status["state"] == "waiting" and status["queued_ahead"] is None
    replayed = _finished(client, "legacy-replayed")
    assert replayed.status_code == 200 and replayed.content.startswith(b"RIFF")
    assert replayed.headers["x-fluctara-operation-id"] == legacy[0].operation_id
    released = client.post(f"/api/v1/audio/operations/{legacy[1].operation_id}/reconcile")
    assert released.status_code == 200 and released.json()["state"] == "released"
    usage = client.get("/api/v1/audio/usage").json()
    assert (usage["completed"], usage["reserved"]) == (1, 0)
    assert (
        hashlib.sha256(replayed.content).hexdigest()
        == (
            client.get(f"/api/v1/audio/operations/{legacy[0].operation_id}").json()[
                "artifact_sha256"
            ]
        )
    )


@pytest.mark.parametrize(
    "name,value",
    [
        ("FLUCTARA_AUDIO_RENDER_WORKERS", "0"),
        ("FLUCTARA_AUDIO_RENDER_WORKERS", "many"),
        ("FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", "26"),
    ],
)
def test_invalid_queue_configuration_refuses_before_admission(
    env: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """Malformed operator settings return 503 and never reserve capacity."""
    monkeypatch.setenv(name, value)
    with TestClient(create_app()) as app:
        app.headers["Authorization"] = f"Bearer {_token()}"
        response = app.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "cfg"})
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": "Audio render queue configuration is invalid"}
    if env.exists():
        with closing(sqlite3.connect(env)) as db, db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
            if "resource_operations" in tables:
                assert db.execute("SELECT COUNT(*) FROM resource_operations").fetchone() == (0,)


def test_damaged_failure_reason_is_unavailable_not_invented(
    client: TestClient, env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unreadable recorded reason returns 503 everywhere instead of a guessed outcome."""
    from fluctara.db.field_seal import seal

    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)

    headers = {"Idempotency-Key": "damaged-reason"}
    first = client.post("/api/v1/audio/generative", json=BODY, headers=headers)
    assert first.status_code == 503 and first.headers["x-fluctara-failure-recorded"] == "true"
    operation_id = first.headers["x-fluctara-operation-id"]
    with closing(sqlite3.connect(env)) as db, db:
        db.execute("UPDATE resource_queue SET failure=?", (seal('{"schema":"unknown"}'),))
    for response in (
        client.post("/api/v1/audio/generative", json=BODY, headers=headers),
        client.get(f"/api/v1/audio/operations/{operation_id}"),
        client.get("/api/v1/audio/operations"),
    ):
        assert response.status_code == 503, response.text
        assert response.json() == {"detail": "Audio result custody is unavailable"}
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


@pytest.mark.parametrize(
    "request_document,detail",
    [
        (
            {"schema": "audio-render.v0", "path": "/api/v1/audio/noise", "body": BODY},
            "Queued audio request has an unsupported format",
        ),
        (
            {"schema": "audio-render.v1", "path": "/api/v1/audio/retired", "body": BODY},
            "Queued audio request names an unavailable generator",
        ),
        (
            {
                "schema": "audio-render.v1",
                "path": "/api/v1/audio/noise",
                "body": {"duration_s": -1},
            },
            "Queued audio parameters are no longer valid",
        ),
    ],
)
def test_stored_requests_that_no_longer_render_are_released_with_reasons(
    env: Path, request_document: dict[str, Any], detail: str
) -> None:
    """Stored work the current release cannot render is refused with a reason, never guessed."""
    operation_id = _queue_stored_request(env, "stored", request_document)
    with TestClient(create_app()) as app:
        app.headers["Authorization"] = f"Bearer {_token()}"
        _until(lambda: _status(env, operation_id) == "released")
        status = app.get(f"/api/v1/audio/operations/{operation_id}").json()
        assert status["failure"] == {"status": 422, "detail": detail}
        assert app.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_every_generator_route_renders_from_its_template_and_bad_routes_refuse(
    env: Path,
) -> None:
    """Each accounted POST route is renderable by template path; conflicting routes fail closed."""
    from fastapi.routing import APIRoute

    from fluctara.api.v1 import audio
    from fluctara.api.v1.audio_render_queue import register_render_route, render_factory
    from fluctara.billing.resource_ledger import ResourceOperation
    from fluctara.billing.resource_results import ResourceResults

    posts = sorted(
        route.path
        for route in audio.router.routes
        if isinstance(route, APIRoute)
        and "POST" in (route.methods or set())
        and "/operations/" not in route.path
    )
    assert len(posts) == 12
    results = ResourceResults(str(env))
    try:
        operation = ResourceOperation(
            "0" * 32, "audio-owner", "i", "audio_generations", "reserved", 1, 0, 1, None, None
        )
        document = {
            "schema": "audio-render.v1",
            "path": "/api/v1/audio/noise",
            "body": NoiseRequest.model_validate(BODY).model_dump(mode="json"),
        }
        rendered = render_factory(results)(operation, document)()
        assert rendered[1] == "audio/wav"
        assert b"".join(cast(Iterator[bytes], rendered[0])).startswith(b"RIFF")
        for path in posts:
            with pytest.raises(Exception) as refused:
                render_factory(results)(
                    operation, {**document, "path": path, "body": {"duration_s": -1}}
                )()
            assert "no longer valid" in str(refused.value)
    finally:
        results.close()

    def needs_more(req: NoiseRequest, extra: int) -> None:
        """Declare a parameter a queued render cannot reproduce."""

    with pytest.raises(RuntimeError, match="unsupported parameters"):
        register_render_route("/api/v1/audio/extra", needs_more, NoiseRequest)

    def replacement(req: NoiseRequest) -> None:
        """Compete for an already registered generator path."""

    with pytest.raises(RuntimeError, match="registered twice"):
        register_render_route("/api/v1/audio/noise", replacement, NoiseRequest)

    def untyped(req: dict[str, Any]) -> None:
        """Accept an unvalidated body that a queued render could not revalidate."""

    router = APIRouter(route_class=AudioResourceRoute)
    with pytest.raises(RuntimeError, match="requires a validated request model"):
        router.post("/api/v1/audio/untyped")(untyped)


@pytest.mark.parametrize(
    "path,endpoint",
    [
        ("/api/v1/audio/contract-empty", _answers_without_content),
        ("/api/v1/audio/contract-untyped", _answers_without_media_type),
    ],
)
def test_generator_answer_that_is_not_audio_is_released_never_published(
    env: Path, path: str, endpoint: Callable[[NoiseRequest], Response]
) -> None:
    """A registered generator that answers without audio is refunded, not stored as a result.

    Without the response check an empty or untyped answer would be published and
    charged as a completed render.
    """
    register_render_route(path, endpoint, NoiseRequest)
    document = {
        "schema": "audio-render.v1",
        "path": path,
        "body": NoiseRequest.model_validate(BODY).model_dump(mode="json"),
    }
    operation_id = _queue_stored_request(env, "contract", document)
    with TestClient(create_app()) as app:
        app.headers["Authorization"] = f"Bearer {_token()}"
        _until(lambda: _status(env, operation_id) == "released")
        status = app.get(f"/api/v1/audio/operations/{operation_id}").json()
        assert status["failure"] == {"status": 500, "detail": "Audio generation failed"}
        assert app.get("/api/v1/audio/usage").json()["remaining"] == 100
    with closing(sqlite3.connect(env)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (0,)


def test_result_removed_between_receipt_check_and_verification_keeps_work_running(
    client: TestClient, env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Custody that disappears after the receipt check is treated as not yet published.

    The removal stands in for external damage between two reads. The waiter answers
    202 running instead of an error or a replacement render; the operation stays
    charged for explicit recovery.
    """
    gate = NoiseGate(monkeypatch)
    headers = {"Idempotency-Key": "removed-during-read"}
    rendered = _finished(client, "removed-during-read")
    assert rendered.status_code == 200, rendered.text
    operation_id = rendered.headers["x-fluctara-operation-id"]
    with closing(sqlite3.connect(env)) as db, db:
        db.execute(
            "UPDATE resource_operations SET status='started',artifact=NULL,artifact_sha256=NULL"
        )
    results = cast(FastAPI, client.app).state.resource_stores.results
    checked = results.receipt

    def receipt_then_removed(owner: str, operation: str) -> object:
        """Return the real receipt, then remove the custody rows before verification."""
        value = checked(owner, operation)
        with closing(sqlite3.connect(env)) as db, db:
            db.execute("DELETE FROM resource_result_chunks")
            db.execute("DELETE FROM resource_results")
        return value

    monkeypatch.setattr(results, "receipt", receipt_then_removed)
    replay = client.post("/api/v1/audio/noise", json=BODY, headers=headers)
    assert replay.status_code == 202, replay.text
    assert replay.json()["state"] == "running"
    assert _status(env, operation_id) == "started" and gate.calls == 1


@pytest.mark.parametrize("location", ["fresh-deployment", ":memory:"])
def test_startup_without_billing_database_creates_no_queue_custody(
    tmp_path: Path, env: Path, monkeypatch: pytest.MonkeyPatch, location: str
) -> None:
    """Startup opens no stores and creates no file when no database can hold queued work.

    A fresh deployment names a billing database that does not exist yet; an
    in-memory database cannot survive the restart that queued work must outlive.
    """
    fresh = tmp_path / "fresh" / "billing.db"
    monkeypatch.setenv(
        "FLUCTARA_BILLING_DB_PATH", location if location == ":memory:" else str(fresh)
    )
    with TestClient(create_app()) as app:
        assert app.get("/health").status_code == 200
        assert getattr(cast(FastAPI, app.app).state, "resource_stores", None) is None
    assert not fresh.parent.exists()


def test_render_failures_map_to_the_status_a_waiting_request_receives() -> None:
    """Failures keep route statuses; oversized, storage, custody and unknown causes are bounded."""
    from fastapi import HTTPException

    from fluctara.api.v1.audio_render_queue import RenderRequestRefused, render_failure
    from fluctara.billing.resource_queue import RenderFailure
    from fluctara.billing.resource_results import ResourceStorageFull
    from fluctara.db.field_seal import PHISealCorruption

    assert render_failure(HTTPException(422, {"receipt": {"passed": False}})) == RenderFailure(
        422, {"receipt": {"passed": False}}
    )
    assert render_failure(HTTPException(422, "x" * 20000)) == RenderFailure(
        422, "Audio generation failed"
    )
    assert render_failure(ResourceStorageFull("full")) == RenderFailure(
        503, "Audio result storage capacity is exhausted"
    )
    assert render_failure(RenderRequestRefused("stale")) == RenderFailure(422, "stale")
    assert render_failure(PHISealCorruption("bad")) == RenderFailure(
        503, "Audio result custody is unavailable"
    )
    assert render_failure(RuntimeError("secret internals")) == RenderFailure(
        500, "Audio generation failed"
    )


@pytest.mark.parametrize("damage", ["not-a-database", "future-queue-schema"])
def test_resume_failure_is_logged_and_other_routes_keep_serving(env: Path, damage: str) -> None:
    """Unusable queue custody at startup neither crashes the app nor gets silently rewritten."""
    if damage == "not-a-database":
        env.write_bytes(b"this is not an SQLite database" * 100)
    else:
        ResourceQueue(str(env)).close()
        with closing(sqlite3.connect(env)) as db, db:
            db.execute("UPDATE schema_version SET version=2 WHERE component='resource-queue'")
    before = env.read_bytes()
    with TestClient(create_app()) as app:
        app.headers["Authorization"] = f"Bearer {_token()}"
        assert app.get("/health").status_code == 200
        if damage == "future-queue-schema":
            refused = app.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "x"})
            assert refused.status_code == 503
            assert refused.json() == {
                "detail": "Audio resource storage requires a compatible release"
            }
    if damage == "not-a-database":
        assert env.read_bytes() == before


def test_shutdown_leaves_a_running_render_its_stores_until_it_finishes(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A render still running at shutdown completes afterwards; malformed wait settings default."""
    gate = NoiseGate(monkeypatch)
    gate.open.clear()
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", "0")
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_SHUTDOWN_SECONDS", "0")
    with TestClient(create_app()) as app:
        app.headers["Authorization"] = f"Bearer {_token()}"
        accepted = app.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "late"})
        assert accepted.status_code == 202
        assert gate.entered.wait(10)
    operation_id = accepted.headers["x-fluctara-operation-id"]
    assert _status(env, operation_id) == "started"
    gate.open.set()
    _until(lambda: _status(env, operation_id) == "succeeded")
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_SHUTDOWN_SECONDS", "never")
    with TestClient(create_app()) as app:
        app.headers["Authorization"] = f"Bearer {_token()}"
        result = app.get(f"/api/v1/audio/operations/{operation_id}/result")
        assert result.status_code == 200 and result.content.startswith(b"RIFF")


def test_admission_without_encryption_and_unreadable_receipt_are_unavailable(
    client: TestClient, env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No request is queued without the key; a damaged receipt on running work is never guessed."""
    from fluctara.db.field_seal import seal

    rendered = _finished(client, "kept")
    assert rendered.status_code == 200
    with closing(sqlite3.connect(env)) as db, db:
        db.execute("UPDATE resource_operations SET status='started'")
        db.execute("UPDATE resource_results SET receipt=?", (seal("{}"),))
    damaged = client.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "kept"})
    assert damaged.status_code == 503
    assert damaged.json() == {"detail": "Audio result custody is unavailable"}
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    refused = client.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "nokey"})
    assert refused.status_code == 503
    assert refused.json() == {"detail": "Audio result custody is unavailable"}
    with closing(sqlite3.connect(env)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_operations").fetchone() == (1,)


def test_streamed_generator_result_is_sealed_and_delivered_byte_exact(
    client: TestClient, env: Path
) -> None:
    """A queued generator that streams its body is published chunk by chunk and replayed exactly."""
    path = "/api/v1/audio/contract-streamed"
    register_render_route(
        path, estimated_output_bytes(_streamed_size)(_streams_blocks), NoiseRequest
    )
    document = {
        "schema": "audio-render.v1",
        "path": path,
        "body": NoiseRequest.model_validate(BODY).model_dump(mode="json"),
    }
    operation_id = _queue_stored_request(env, "streamed", document)
    client.get("/api/v1/audio/usage")  # Any request wakes idle workers for stored work.
    _until(lambda: _status(env, operation_id) == "succeeded")
    result = client.get(f"/api/v1/audio/operations/{operation_id}/result")
    assert result.status_code == 200
    assert result.content == _STREAM_BLOCK * 2
    assert result.headers["content-disposition"] == "attachment; filename=streamed.bin"
    with closing(sqlite3.connect(env)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_result_chunks").fetchone() == (2,)


def test_generator_output_estimate_refuses_work_the_storage_budget_cannot_hold(
    client: TestClient, env: Path
) -> None:
    """An estimate above the remaining budget releases the work before the generator runs."""
    calls = 0

    def oversized(req: NoiseRequest) -> RenderedStreamResponse:
        """Count calls; the storage check must prevent every one."""
        nonlocal calls
        calls += 1
        return _streams_blocks(req)

    path = "/api/v1/audio/contract-oversized"
    register_render_route(path, estimated_output_bytes(lambda _req: 2**40)(oversized), NoiseRequest)
    document = {
        "schema": "audio-render.v1",
        "path": path,
        "body": NoiseRequest.model_validate(BODY).model_dump(mode="json"),
    }
    operation_id = _queue_stored_request(env, "oversized", document)
    client.get("/api/v1/audio/usage")
    _until(lambda: _status(env, operation_id) == "released")
    status = client.get(f"/api/v1/audio/operations/{operation_id}").json()
    assert status["failure"] == {
        "status": 503,
        "detail": "Audio result storage capacity is exhausted",
    }
    assert calls == 0


def test_rendered_stream_response_serves_its_chunks_with_the_declared_length() -> None:
    """Outside the queue the response streams like any streaming response."""
    app = FastAPI()

    @app.get("/stream")
    def stream() -> RenderedStreamResponse:
        """Serve two blocks directly."""
        return _streams_blocks(NoiseRequest.model_validate(BODY))

    with TestClient(app) as direct:
        response = direct.get("/stream")
    assert response.status_code == 200
    assert response.headers["content-length"] == str(2 * len(_STREAM_BLOCK))
    assert response.content == _STREAM_BLOCK * 2
