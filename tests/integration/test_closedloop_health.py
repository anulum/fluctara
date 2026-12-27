# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop responsiveness under account contention
"""Exercise the first HTTP probe while a real WebSocket ingest waits on another process."""

from __future__ import annotations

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
import sys
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror

mirror = ClosedLoopStateMirror(sys.argv[1])
with mirror.side_effect_guard(sys.argv[2]):
    print("held", flush=True)
    sys.stdin.readline()
mirror.close()
"""


def _drive_ingest(ws: WebSocketTestSession, sent: threading.Event) -> list[str]:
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
    return replies


def test_ws_closedloop_mirror_flock_does_not_block_health_event_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``/health`` answers while an ingest waits for the guard that another process holds.

    The other process keeps the guard until every answer has arrived. A wait on the event
    loop would therefore never end, whatever the speed of the computer.
    """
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

            with subprocess.Popen(
                [sys.executable, "-c", _HOLD_GUARD_SCRIPT, str(mirror_db), account],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as holder:
                assert holder.stdin is not None and holder.stdout is not None
                assert holder.stdout.readline().strip() == "held"

                sent = threading.Event()
                executor = ThreadPoolExecutor(max_workers=2)
                try:
                    sender = executor.submit(_drive_ingest, ws, sent)
                    assert sent.wait(timeout=300), "ingest did not start"
                    time.sleep(0.25)  # Let the ingest reach the guard.
                    for _ in range(10):
                        answer = executor.submit(client.get, "/health").result(timeout=300)
                        assert answer.status_code == 200
                        time.sleep(0.1)
                    assert not sender.done(), "the ingest passed the guard that is still held"
                    assert holder.poll() is None
                finally:
                    # Without the release a loop that waits for the guard could not shut down.
                    holder.stdin.close()
                    executor.shutdown(wait=False, cancel_futures=True)
                assert sender.result(timeout=300), "expected closedloop replies after the release"
                assert holder.wait(timeout=300) == 0
    finally:
        reset_coordinators()
        reset_rights_store()
