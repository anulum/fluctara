# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ambient load and cancellation tests
"""Real render admission with bounded failure injection for stalled native work."""

from __future__ import annotations

import asyncio
import time
from threading import Event

import pytest

from fluctara.audio import ambient_admission
from fluctara.audio.ambient_admission import AmbientAdmission
from fluctara.audio.ambient_chunks import AmbientChunkError
from fluctara.contracts.ambient_playback import AmbientChunkRequest


def request() -> AmbientChunkRequest:
    return AmbientChunkRequest(
        schema_version="fluctara.ambient-chunk-request.v1",
        source_id="procedural-gentle-rain",
        source_version="1.0.0",
        sample_rate_hz=48000,
        start_frame=0,
        frame_count=64,
        request_id="admission-test",
        playback_epoch=0,
        selection_revision=0,
    )


async def test_sliding_rate_budgets_expire_without_retaining_principals() -> None:
    pytest.importorskip("fluctara_engine")
    now = [100.0]
    admission = AmbientAdmission(clock=lambda: now[0])
    for _ in range(120):
        assert await admission.render("one", request())
    with pytest.raises(AmbientChunkError, match="ambient_rate_limited"):
        await admission.render("one", request())
    for i in range(1080):
        await admission.render(f"other-{i}", request())
    with pytest.raises(AmbientChunkError, match="ambient_rate_limited"):
        await admission.render("new", request())
    now[0] += 60
    await admission.render("one", request())
    assert admission.observations()["window_admissions"] == 1
    assert admission.observations()["active"] == 0
    assert admission.observations()["retained_tasks"] == 0
    assert admission.observations()["rate_rejected"] == 2


async def test_source_version_failure_is_observable_without_identity_labels() -> None:
    admission = AmbientAdmission()
    invalid = request().model_copy(update={"source_version": "0.9.0"})
    with pytest.raises(AmbientChunkError, match="ambient_source_inactive"):
        await admission.render("private-user", invalid)
    observations = admission.observations()
    assert observations["source_rejected"] == 1
    assert observations["render_failed"] == 1
    assert "private-user" not in str(observations)


async def test_executor_shutdown_refuses_work_without_leaking_a_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unavailable(*args: object, **kwargs: object) -> None:
        raise RuntimeError("executor already closed")

    monkeypatch.setattr(ambient_admission._executor, "submit", unavailable)
    admission = AmbientAdmission()
    with pytest.raises(AmbientChunkError, match="ambient_executor_unavailable"):
        await admission.render("caller", request())
    assert admission.observations()["active"] == 0


def test_closing_caller_loop_does_not_release_running_native_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started, release = Event(), Event()

    def stalled(_: AmbientChunkRequest) -> bytes:
        started.set()
        if not release.wait(120):
            raise RuntimeError("native worker test timed out")
        return b"finished"

    monkeypatch.setattr(ambient_admission, "render_ambient_chunk", stalled)
    admission = AmbientAdmission()

    async def abandon() -> None:
        task = asyncio.create_task(admission.render("closing-loop", request()))
        while not started.is_set():
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    try:
        asyncio.run(abandon())
        assert admission.observations()["active"] == 1
    finally:
        release.set()
        deadline = time.monotonic() + 120
        while admission.observations()["active"] and time.monotonic() < deadline:
            time.sleep(0.001)
    assert admission.observations()["active"] == 0
    assert admission.observations()["retained_tasks"] == 0


async def test_cancellation_keeps_slots_until_native_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = Event()
    release = Event()

    def stalled(_: AmbientChunkRequest) -> bytes:
        started.set()
        if not release.wait(120):
            raise RuntimeError("test render release deadline exceeded")
        return b"completed"

    monkeypatch.setattr(ambient_admission, "render_ambient_chunk", stalled)
    admission = AmbientAdmission()
    tasks = [
        asyncio.create_task(admission.render(user, request())) for user in ("a", "a", "b", "b")
    ]
    try:
        assert await asyncio.to_thread(started.wait, 120)
        while admission.observations()["active"] != 4:
            await asyncio.sleep(0)
        with pytest.raises(AmbientChunkError, match="ambient_busy"):
            await admission.render("c", request())
        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[0]
        assert admission.observations()["active"] == 4
        with pytest.raises(AmbientChunkError, match="ambient_busy"):
            await admission.render("a", request())
    finally:
        release.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        deadline = time.monotonic() + 120
        while admission.observations()["active"] and time.monotonic() < deadline:
            await asyncio.sleep(0.001)
    assert admission.observations()["active"] == 0
    assert admission.observations()["retained_tasks"] == 0
    assert admission.observations()["caller_cancelled"] == 1


async def test_principal_limit_and_failed_render_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    release = Event()

    def failed(_: AmbientChunkRequest) -> bytes:
        release.wait(120)
        raise AmbientChunkError(503, "ambient_renderer_unavailable")

    monkeypatch.setattr(ambient_admission, "render_ambient_chunk", failed)
    admission = AmbientAdmission()
    tasks = [asyncio.create_task(admission.render("same", request())) for _ in range(2)]
    try:
        while admission.observations()["active"] != 2:
            await asyncio.sleep(0)
        with pytest.raises(AmbientChunkError, match="ambient_busy"):
            await admission.render("same", request())
    finally:
        release.set()
        results = await asyncio.gather(*tasks, return_exceptions=True)
    assert all(isinstance(result, AmbientChunkError) for result in results)
    assert admission.observations()["active"] == 0
    assert admission.observations()["render_failed"] == 2
