# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop responsiveness under account contention
"""Exercise the first HTTP probe while a real WebSocket ingest waits on another process."""

from __future__ import annotations

import gc
import logging
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.biometrics.demo_signals import simulated_rr_interval, synthetic_eeg_frame
from fluctara.closedloop.provider import reset_coordinators
from fluctara.platform.auth import ACCESS_COOKIE, create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_HOLD_GUARD_SCRIPT = """
import sys, time
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror

mirror = ClosedLoopStateMirror(sys.argv[1])
with mirror.side_effect_guard(sys.argv[2]):
    print("held", flush=True)
    time.sleep(float(sys.argv[3]))
    print(time.perf_counter(), flush=True)
mirror.close()
"""


def _drive_ingest(ws: WebSocketTestSession, sent: threading.Event) -> tuple[list[str], float]:
    """Send six ingest frames and record each reply's type."""
    replies: list[str] = []
    for step in range(1, 7):
        ws.send_json(
            {
                "action": "ingest",
                "data": {
                    "hr_rr_ms": simulated_rr_interval(0.8, step),
                    "eeg_channels": [synthetic_eeg_frame(step)],
                },
            }
        )
        sent.set()
        frame = ws.receive_json()
        replies.append(str(frame["type"]))
        if frame["type"] == "adaptation" and str(frame["event"].get("action", "")).startswith(
            "adjust_frequency:"
        ):
            replies.append(str(ws.receive_json()["type"]))
    return replies, time.perf_counter()


def _loop_delays(client: TestClient, stop: threading.Event) -> list[float]:
    """Measure dispatch to the same loop independently of HTTP and database work."""
    portal = client.portal
    assert portal is not None
    delays = []
    while not stop.is_set():
        sent = time.perf_counter()
        delays.append(portal.call(time.perf_counter) - sent)
        stop.wait(0.025)
    return delays


def test_ws_closedloop_mirror_flock_does_not_block_health_event_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cross-process account-guard flock waits must run off the event loop so /health stays fast."""
    account = "ws-loop-nonblock-user"
    mirror_db = tmp_path / "closedloop_mirror.db"
    monkeypatch.setenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", str(mirror_db))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_coordinators()
    reset_rights_store()
    get_rights_store().record_grant(
        account,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.nonblock",
    )
    token = create_token(account, _AUTH_SECRET)
    hold_seconds = 2.5

    try:
        with (
            TestClient(create_app()) as client,
            client.websocket_connect(
                "/ws/closedloop",
                headers={"Cookie": f"{ACCESS_COOKIE}={token}"},
            ) as ws,
        ):
            ws.send_json({"action": "start", "command_generation": True})
            started = ws.receive_json()
            assert started["type"] == "started"

            # Reclaim cyclic app graphs from earlier tests before timing this app.
            # Keep GC enabled and the first HTTP request inside the measured window.
            gc.collect()
            with subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    _HOLD_GUARD_SCRIPT,
                    str(mirror_db),
                    account,
                    str(hold_seconds),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as holder:
                assert holder.stdout is not None
                assert holder.stdout.readline().strip() == "held"

                stop = threading.Event()
                sent = threading.Event()
                executor = ThreadPoolExecutor(max_workers=2)
                try:
                    observer = executor.submit(_loop_delays, client, stop)
                    sender = executor.submit(_drive_ingest, ws, sent)
                    assert sent.wait(timeout=120), "ingest did not start"
                    time.sleep(0.25)
                    pending = not sender.done()
                    before = gc.get_stats()[2]["collections"]
                    cpu_start = time.process_time()
                    measurements = []
                    for _ in range(10):
                        t0 = time.perf_counter()
                        resp = client.get("/health")
                        end = time.perf_counter()
                        measurements.append((end, end - t0))
                        assert resp.status_code == 200
                        time.sleep(0.1)

                    cpu = time.process_time() - cpu_start
                    collections = gc.get_stats()[2]["collections"] - before
                    stop.set()
                    delays = observer.result(timeout=120)
                    replies, finished = sender.result(timeout=120)
                finally:
                    stop.set()
                    executor.shutdown(wait=False, cancel_futures=True)
                assert replies, "expected closedloop replies after guard release"
                holder.wait(timeout=120)
                released = float(holder.stdout.readline())
                overlap = sum(end <= released for end, _ in measurements)
                latencies = [round(dt * 1000, 2) for _, dt in measurements]
                evidence = (
                    f"/health ms={latencies}, under lock={overlap}, ingest pending={pending}, "
                    f"max loop delay={max(delays):.3f}s, CPU={cpu:.3f}s, full GC={collections}"
                )
                logging.getLogger(__name__).info(evidence)
                assert max(dt for _, dt in measurements) < 0.75, evidence
                assert pending and overlap > 0 and finished >= released, evidence
            assert holder.returncode == 0
    finally:
        reset_coordinators()
        reset_rights_store()
