# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio HTTP accounting integration
"""Exercise authenticated production routes, native bytes and persistent replay."""

import hashlib
import io
import json
import sqlite3
import time
import wave
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import BaseModel
from starlette.requests import Request

from fluctara.api.v1 import billing
from fluctara.api.v1.audio import NoiseRequest
from fluctara.api.v1.audio_accounting import _admit
from fluctara.audio.synthesizer import _HAS_RUST
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _reserve_audio_units(tmp_path: Path, count: int) -> None:
    """Fill part of the real technical window without spending HTTP burst capacity."""
    ledger = ResourceLedger(str(tmp_path / "billing.db"))
    now = int(time.time())
    try:
        start, end = ledger.technical_window("audio-owner", now=now)
        for index in range(count):
            ledger.reserve(
                ResourceIntent(
                    "audio-owner",
                    f"pending-{index}",
                    "audio_generations",
                    f"{index:064x}",
                    "technical-capacity.v1",
                    "FREE",
                    start,
                    end,
                    100,
                ),
                now=now,
            )
    finally:
        ledger.close()


@pytest.mark.parametrize("duplicate", [False, True])
def test_independent_http_workers_contend_for_last_unit(
    client: TestClient, tmp_path: Path, duplicate: bool
) -> None:
    """Two application lifetimes share final-slot admission and exact replay at full capacity."""
    _reserve_audio_units(tmp_path, 99)
    body = {"duration_s": 0.1, "sample_rate": 8000}
    barrier = Barrier(2)
    with TestClient(create_app()) as other:
        other.headers.update(client.headers)

        def render(job: tuple[TestClient, str, str]) -> tuple[str, str, Response]:
            """Synchronise independent HTTP requests before entering their real native routes."""
            transport, key, endpoint = job
            barrier.wait(timeout=10)
            return (
                key,
                endpoint,
                transport.post(endpoint, json=body, headers={"Idempotency-Key": key}),
            )

        jobs = [
            (client, "last-one", "/api/v1/audio/binaural"),
            (
                other,
                "last-one" if duplicate else "last-two",
                "/api/v1/audio/binaural" if duplicate else "/api/v1/audio/noise",
            ),
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(render, jobs))
    statuses = [response.status_code for _, _, response in responses]
    if duplicate:
        # The second request finds the queued operation and waits for the same render.
        assert statuses == [200, 200], statuses
        assert responses[0][2].content == responses[1][2].content
        assert (
            responses[0][2].headers["x-fluctara-operation-id"]
            == responses[1][2].headers["x-fluctara-operation-id"]
        )
    else:
        assert sorted(statuses) == [200, 429], statuses
        refused = next(response for _, _, response in responses if response.status_code == 429)
        assert refused.json()["detail"] == "Resource operation capacity exhausted"
        assert 0 < int(refused.headers["retry-after"]) <= 86400
    key, endpoint, winner = next(row for row in responses if row[2].status_code == 200)
    replay = client.post(endpoint, json=body, headers={"Idempotency-Key": key})
    assert replay.status_code == 200, replay.text
    assert replay.content == winner.content and replay.content.startswith(b"RIFF")
    assert replay.headers["x-fluctara-operation-id"] == winner.headers["x-fluctara-operation-id"]
    usage = client.get("/api/v1/audio/usage").json()
    assert (usage["remaining"], usage["reserved"], usage["running"], usage["completed"]) == (
        0,
        99,
        0,
        1,
    )
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_operations").fetchone() == (100,)
        assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (1,)


@pytest.fixture
def initial_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Serve the real application with isolated billing storage and actual signed auth."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-audio-accounting-key")
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    value = TestClient(create_app(cors_origins=["https://app.fluctara.com"]))
    value.headers["Authorization"] = f"Bearer {create_token('audio-owner', _AUTH_SECRET)}"
    value.headers["Idempotency-Key"] = "audio-request-one"
    return value


@pytest.fixture
def client(initial_client: TestClient) -> Iterator[TestClient]:
    """Keep one app running unless the test owns the restart boundary explicitly."""
    with initial_client as active:
        yield active


def test_real_audio_replays_and_rejects_changed_intent(client: TestClient, tmp_path: Path) -> None:
    """Defaults normalise identically; an intent cannot change payload or generator."""
    preflight = client.options(
        "/api/v1/audio/binaural",
        headers={
            "Origin": "https://app.fluctara.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,idempotency-key,x-csrf-token",
        },
    )
    assert preflight.status_code == 200
    assert "idempotency-key" in preflight.headers["access-control-allow-headers"].lower()
    body = {"duration_s": 0.1, "sample_rate": 8000}
    first = client.post("/api/v1/audio/binaural", json=body)
    assert first.status_code == 200, first.text
    with wave.open(io.BytesIO(first.content)) as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getnframes()) == (2, 8000, 800)
    replay = client.post("/api/v1/audio/binaural", json={**body, "carrier_hz": 400.0})
    assert replay.status_code == 200
    assert replay.content == first.content
    assert replay.headers["x-fluctara-operation-id"] == first.headers["x-fluctara-operation-id"]
    reused = {"detail": "Intent already names a different resource operation"}
    changed = client.post("/api/v1/audio/binaural", json={**body, "beat_hz": 15})
    assert (changed.status_code, changed.json()) == (409, reused)
    other_generator = client.post("/api/v1/audio/noise", json=body)
    assert (other_generator.status_code, other_generator.json()) == (409, reused)
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT resource,status,units FROM resource_operations").fetchall() == [
            ("audio_generations", "succeeded", 1)
        ]
    assert client.get("/api/v1/membership/listening").json()["usage"]["used"] == 0


def test_validation_identity_and_catalogue_do_not_consume_units(
    client: TestClient, tmp_path: Path
) -> None:
    """Reject malformed bodies or missing intent before admission; reads remain available."""
    assert client.post("/api/v1/audio/binaural", json={"duration_s": -1}).status_code == 422
    del client.headers["Idempotency-Key"]
    assert client.post("/api/v1/audio/binaural", json={"duration_s": 0.1}).status_code == 428
    assert client.get("/api/v1/audio/generators").status_code == 200
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert (
            db.execute("SELECT name FROM sqlite_master WHERE name='resource_operations'").fetchone()
            is None
        )


def test_restart_and_foreign_account_keep_separate_results(
    initial_client: TestClient, tmp_path: Path
) -> None:
    """A second app lifetime replays durable output; another owner cannot reuse its receipt."""
    body = {"duration_s": 0.1, "sample_rate": 8000}
    with initial_client as client:
        first = client.post("/api/v1/audio/noise", json=body)
        assert first.status_code == 200, first.text
    with TestClient(create_app()) as restarted:
        restarted.headers.update(client.headers)
        replay = restarted.post("/api/v1/audio/noise", json=body)
        assert replay.status_code == 200
        assert replay.content == first.content
        assert replay.headers["x-fluctara-operation-id"] == first.headers["x-fluctara-operation-id"]
        restarted.headers["Authorization"] = (
            f"Bearer {create_token('other-audio-owner', _AUTH_SECRET)}"
        )
        other = restarted.post("/api/v1/audio/noise", json=body)
        assert other.status_code == 200
        assert other.headers["x-fluctara-operation-id"] != first.headers["x-fluctara-operation-id"]
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_operations").fetchone() == (2,)


def test_generators_share_capacity_but_replay_and_reads_are_free(
    client: TestClient, tmp_path: Path
) -> None:
    """Different generators share the full free allowance and replay costs nothing."""
    _reserve_audio_units(tmp_path, 98)
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 2
    body = {"duration_s": 0.1, "sample_rate": 8000}
    first = client.post("/api/v1/audio/binaural", json=body)
    assert first.status_code == 200, first.text
    second = client.post("/api/v1/audio/noise", json=body, headers={"Idempotency-Key": "second"})
    assert second.status_code == 200, second.text
    assert second.headers["x-fluctara-operation-id"] != first.headers["x-fluctara-operation-id"]
    denied = client.post(
        "/api/v1/audio/monaural", json=body, headers={"Idempotency-Key": "over-limit"}
    )
    assert (denied.status_code, denied.json()) == (
        429,
        {"detail": "Resource operation capacity exhausted"},
    )
    assert int(denied.headers["retry-after"]) > 0
    replay = client.post("/api/v1/audio/binaural", json=body)
    assert replay.status_code == 200 and replay.content == first.content
    for _ in range(3):
        assert client.get("/api/v1/audio/generators").status_code == 200
        assert client.get("/api/v1/audio/unknown").status_code == 404
    usage = client.get("/api/v1/audio/usage").json()
    assert (usage["remaining"], usage["reserved"], usage["running"], usage["completed"]) == (
        0,
        98,
        0,
        2,
    )


def test_stale_account_guard_prevents_admission(client: TestClient, tmp_path: Path) -> None:
    """A request prepared under another account cannot charge the currently signed-in user."""
    response = client.post(
        "/api/v1/audio/noise",
        json={"duration_s": 0.1},
        headers={"X-Fluctara-Account-ID": "previous-owner"},
    )
    assert response.status_code == 409, response.text
    assert response.json() == {
        "detail": "Account changed; reopen the render in the current account"
    }
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert (
            db.execute("SELECT name FROM sqlite_master WHERE name='resource_operations'").fetchone()
            is None
        )


def test_running_intent_replay_waits_for_original_worker(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HTTP replay cannot steal an admitted worker or manufacture a replacement WAV.

    After the bounded wait the request is accepted with the running state, so the
    client keeps its identity and follows the operation instead of rendering again.
    """
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", "1")
    body = {"duration_s": 0.1, "sample_rate": 8000}
    canonical = json.dumps(
        {
            "schema": "audio-render.v1",
            "path": "/api/v1/audio/noise",
            "body": NoiseRequest.model_validate(body).model_dump(mode="json"),
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    ledger = ResourceLedger(str(tmp_path / "billing.db"))
    try:
        now = int(time.time())
        start, end = ledger.technical_window("audio-owner", now=now)
        row = ledger.reserve(
            ResourceIntent(
                "audio-owner",
                "audio-request-one",
                "audio_generations",
                hashlib.sha256(canonical).hexdigest(),
                "technical-capacity.v1",
                "FREE",
                start,
                end,
                100,
            ),
            now=now,
        )
        worker = ledger.start("audio-owner", row.operation_id)
        assert worker is not None
        response = client.post("/api/v1/audio/noise", json=body)
        assert response.status_code == 202, response.text
        assert response.json() == {
            "operation_id": row.operation_id,
            "status": "started",
            "state": "running",
            "queued_ahead": None,
        }
        assert response.headers["retry-after"] == "2"
        assert response.headers["x-fluctara-operation-state"] == "running"
        assert response.headers["location"] == f"/api/v1/audio/operations/{row.operation_id}"
        assert ledger.get("audio-owner", row.operation_id).status == "started"
        assert ledger.used("audio-owner", "audio_generations", start, end) == 1
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (0,)
        ledger.release("audio-owner", row.operation_id, worker=worker)
    finally:
        ledger.close()


def test_confirmed_generator_failure_requires_new_intent(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing configured model refunds once and replay cannot silently dispatch again."""
    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)
    body = {"duration_s": 0.1, "sample_rate": 8000}
    first = client.post("/api/v1/audio/generative", json=body)
    assert first.status_code == 503, first.text
    assert first.json() == {"detail": "Generative model is not configured"}
    replay = client.post("/api/v1/audio/generative", json=body)
    # The released operation answers its original refusal again, as a conflict.
    assert (replay.status_code, replay.json()) == (
        409,
        {"detail": "Generative model is not configured"},
    )
    assert replay.headers["x-fluctara-operation-state"] == "released"
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT status FROM resource_operations").fetchall() == [("released",)]
        assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (0,)


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_attractor_state_is_refused_before_admission(
    client: TestClient, tmp_path: Path, number: str
) -> None:
    """Nonfinite nested state cannot reach native generation or establish a quota window.

    Since 2026-12-01 the request model refuses it (``allow_inf_nan=False``), before the
    admission digest that refused it until then.
    """
    response = client.post(
        "/api/v1/audio/chaos",
        content='{"duration_s":0.1,"initial_state":[' + number + ",0.1,0.1]}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422, response.text
    (error,) = response.json()["detail"]
    assert (error["type"], error["loc"]) == ("finite_number", ["body", "initial_state", 0])
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert (
            db.execute("SELECT name FROM sqlite_master WHERE name='resource_operations'").fetchone()
            is None
        )


def test_digest_refuses_a_non_finite_value_that_a_render_model_admits() -> None:
    """A render model that admitted NaN is still refused with 422 before any store opens.

    Every current audio request model refuses non-finite numbers at validation, so this
    guard is the last line: the request below carries no application, so reaching the
    resource stores would fail differently.
    """

    class LenientRender(BaseModel):
        phase_offset: float

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/audio/binaural",
            "headers": [(b"idempotency-key", b"intent-1")],
            "query_string": b"",
            "server": ("testserver", 80),
            "scheme": "http",
            "state": {"user_id": "owner-1"},
        }
    )
    with pytest.raises(HTTPException) as refused:
        _admit(request, LenientRender(phase_offset=float("nan")))
    assert (refused.value.status_code, refused.value.detail) == (
        422,
        "Audio parameters must be finite JSON values",
    )


def test_result_storage_overflow_releases_without_audio(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real native render that cannot fit rolls back all custody and refunds once."""
    monkeypatch.setenv("FLUCTARA_RESOURCE_STORAGE_BYTES", "2000")
    response = client.post("/api/v1/audio/noise", json={"duration_s": 0.1, "sample_rate": 8000})
    assert response.status_code == 503, response.text
    assert response.headers["x-fluctara-operation-state"] == "released"
    assert response.json() == {"detail": "Audio result storage capacity is exhausted"}
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT status FROM resource_operations").fetchall() == [("released",)]
        assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM resource_result_chunks").fetchone() == (0,)


@pytest.mark.parametrize("shortfall", [1, 0])
def test_audio_publication_at_encrypted_byte_limit(
    initial_client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shortfall: int
) -> None:
    """Include prior ciphertext, every chunk and the receipt when charging a second render."""
    path = tmp_path / "billing.db"
    route = "/api/v1/audio/binaural"
    body = {"duration_s": 2.0, "sample_rate": 48000}
    with initial_client as client:
        first = client.post(route, json=body)
        assert first.status_code == 200, first.text

    # Equal PCM lengths and fixed-width operation IDs give equal sealed sizes.
    # Measure the actual envelopes so no cipher overhead is hard-coded.
    with closing(sqlite3.connect(path)) as db:
        receipt, chunks = _retained_audio(db)
    assert len(receipt) == 1 and len(chunks) > 1
    size = sum(map(len, receipt + chunks))
    monkeypatch.setenv("FLUCTARA_RESOURCE_STORAGE_BYTES", str(2 * size - shortfall))
    headers = {"Idempotency-Key": "second-binaural"}
    with TestClient(create_app()) as restarted:
        restarted.headers.update(client.headers)
        second = restarted.post(route, json=body, headers=headers)
        retry = restarted.post(route, json=body, headers=headers)
        assert retry.headers["x-fluctara-operation-id"] == second.headers["x-fluctara-operation-id"]
        assert second.headers["x-fluctara-operation-id"] != first.headers["x-fluctara-operation-id"]
        if shortfall:
            assert (second.status_code, retry.status_code) == (503, 409)
            assert (
                second.json()
                == retry.json()
                == {"detail": "Audio result storage capacity is exhausted"}
            )
            assert second.headers["x-fluctara-operation-state"] == "released"
        else:
            assert (second.status_code, retry.status_code) == (200, 200)
            assert retry.content == second.content
            assert len(second.content) == len(first.content)
        original = restarted.post(route, json=body)
        assert original.status_code == 200 and original.content == first.content
        usage = restarted.get("/api/v1/audio/usage").json()
        assert (usage["completed"], usage["running"], usage["remaining"]) == (
            2 - shortfall,
            0,
            98 + shortfall,
        )

    with closing(sqlite3.connect(path)) as db:
        after_receipts, after_chunks = _retained_audio(db)
    if shortfall:
        assert (after_receipts, after_chunks) == (receipt, chunks)
    else:
        assert len(after_receipts) == 2 and len(after_chunks) == 2 * len(chunks)
        assert sum(map(len, after_receipts + after_chunks)) == 2 * size


def _retained_audio(db: sqlite3.Connection) -> tuple[list[bytes], list[bytes]]:
    """Snapshot the sealed HTTP results in insertion order without decrypting them."""
    receipts = db.execute("SELECT CAST(receipt AS BLOB) FROM resource_results ORDER BY rowid")
    chunks = db.execute("SELECT CAST(payload AS BLOB) FROM resource_result_chunks ORDER BY rowid")
    return [row[0] for row in receipts], [row[0] for row in chunks]


def test_lowered_storage_budget_preserves_http_replay_and_refuses_new_work(
    initial_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A restarted worker can recover completed output above the new operator limit."""
    body = {"duration_s": 0.1, "sample_rate": 8000}
    with initial_client as client:
        rendered = client.post("/api/v1/audio/noise", json=body)
        assert rendered.status_code == 200, rendered.text
    monkeypatch.setenv("FLUCTARA_RESOURCE_STORAGE_BYTES", "1")
    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)
    with TestClient(create_app()) as restarted:
        restarted.headers.update(client.headers)
        replay = restarted.post("/api/v1/audio/noise", json=body)
        assert replay.status_code == 200 and replay.content == rendered.content
        assert (
            replay.headers["x-fluctara-operation-id"] == rendered.headers["x-fluctara-operation-id"]
        )
        refused = restarted.post(
            "/api/v1/audio/generative", json=body, headers={"Idempotency-Key": "new-render"}
        )
        assert refused.status_code == 503
        # Storage refusal must precede entering the generator's missing-model failure.
        assert refused.json() == {"detail": "Audio result storage capacity is exhausted"}
        assert refused.headers["x-fluctara-operation-state"] == "released"
        usage = restarted.get("/api/v1/audio/usage").json()
        assert (usage["completed"], usage["running"], usage["remaining"]) == (1, 0, 99)


def test_impossible_pcm_storage_is_refused_before_native_computation(
    initial_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Skip impossible native work but preserve deliberate retry after operator capacity changes."""

    from fluctara.audio import generator_streams
    from fluctara.audio.pcm_stream import PcmWavStream

    calls = 0
    original = generator_streams.noise_stream

    def observed_noise(**arguments: Any) -> PcmWavStream:
        """Observe dispatch while retaining the actual noise render."""
        nonlocal calls
        calls += 1
        return original(**arguments)

    monkeypatch.setattr(generator_streams, "noise_stream", observed_noise)
    monkeypatch.setenv("FLUCTARA_RESOURCE_STORAGE_BYTES", "1000")
    body = {"duration_s": 0.1, "sample_rate": 8000}
    with initial_client as client:
        failed = client.post(
            "/api/v1/audio/noise", json=body, headers={"Idempotency-Key": "too-large"}
        )
        assert failed.status_code == 503
        assert failed.headers["x-fluctara-operation-state"] == "released"
        assert calls == 0
        assert client.get("/api/v1/audio/usage").json()["remaining"] == 100
    monkeypatch.setenv("FLUCTARA_RESOURCE_STORAGE_BYTES", "100000")
    with TestClient(create_app()) as restarted:
        restarted.headers.update(client.headers)
        old = restarted.post(
            "/api/v1/audio/noise", json=body, headers={"Idempotency-Key": "too-large"}
        )
        assert (old.status_code, old.json()) == (
            409,
            {"detail": "Audio result storage capacity is exhausted"},
        )
        assert calls == 0
        fresh = restarted.post(
            "/api/v1/audio/noise", json=body, headers={"Idempotency-Key": "explicit-new-render"}
        )
        assert fresh.status_code == 200 and calls == 1
        assert fresh.content.startswith(b"RIFF")
        assert restarted.get("/api/v1/audio/usage").json()["remaining"] == 99


@pytest.mark.parametrize(
    "endpoint,body",
    [
        (
            "multichannel",
            {
                "duration_s": 0.1,
                "sample_rate": 8000,
                "carriers": [
                    {"type": "binaural", "carrier_hz": 200, "beat_hz": 8, "amplitude": 0.5}
                ],
            },
        ),
        ("environmental-mix", {"duration_s": 1, "sample_rate": 48000}),
        ("soundscape-library/build", {"duration_seconds": 1, "sample_rate_hz": 48000}),
    ],
)
def test_zip_pcm_cannot_exceed_storage_before_dispatch(
    initial_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    endpoint: str,
    body: dict[str, object],
) -> None:
    """Reject impossible ZIPs before synthesis, then exercise actual output after restart."""
    import zipfile

    from fluctara.audio import generator_streams
    from fluctara.audio.synthesizer import AudioSynthesizer

    calls = 0
    original_init = AudioSynthesizer.__init__
    original_archive = generator_streams.multichannel_archive

    def observed_init(engine: AudioSynthesizer, sample_rate: int = 44100) -> None:
        """Count real engine construction without substituting its native implementation."""
        nonlocal calls
        calls += 1
        original_init(engine, sample_rate)

    def observed_archive(*arguments: Any, **options: Any) -> Any:
        """Count the stem archive render, which builds no synthesizer."""
        nonlocal calls
        calls += 1
        return original_archive(*arguments, **options)

    monkeypatch.setattr(AudioSynthesizer, "__init__", observed_init)
    monkeypatch.setattr(generator_streams, "multichannel_archive", observed_archive)
    monkeypatch.setenv("FLUCTARA_RESOURCE_STORAGE_BYTES", "1")
    with initial_client as client:
        response = client.post(
            "/api/v1/audio/" + endpoint, json=body, headers={"Idempotency-Key": "zip-too-large"}
        )
        assert response.status_code == 503
        assert response.headers["x-fluctara-operation-state"] == "released"
        assert response.json()["detail"] == "Audio result storage capacity is exhausted"
        assert client.get("/api/v1/audio/usage").json()["remaining"] == 100

        assert calls == 0
    if endpoint != "multichannel" and not _HAS_RUST:
        pytest.skip("the refusal ran; rendering this package needs fluctara_engine")
    monkeypatch.setenv("FLUCTARA_RESOURCE_STORAGE_BYTES", "100000000")
    with TestClient(create_app()) as restarted:
        restarted.headers.update(client.headers)
        previous = restarted.post(
            "/api/v1/audio/" + endpoint, json=body, headers={"Idempotency-Key": "zip-too-large"}
        )
        assert previous.status_code == 409
        assert previous.json() == response.json()
        assert restarted.get("/api/v1/audio/usage").json()["remaining"] == 100
        generated = restarted.post(
            "/api/v1/audio/" + endpoint, json=body, headers={"Idempotency-Key": "zip-explicit-new"}
        )
        assert generated.status_code == 200, generated.text
        assert calls > 0
        with zipfile.ZipFile(io.BytesIO(generated.content)) as archive:
            wavs = [entry for entry in archive.infolist() if entry.filename.endswith(".wav")]
            assert len(wavs) == (2 if endpoint == "multichannel" else 3)
            assert all(entry.compress_type == zipfile.ZIP_STORED for entry in wavs)
        usage = restarted.get("/api/v1/audio/usage").json()
        assert (usage["completed"], usage["running"], usage["remaining"]) == (1, 0, 99)
