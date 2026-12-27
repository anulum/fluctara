# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensor sockets during a partial engine installation
"""Check public socket refusals when a newly discovered package has no native projector."""

from __future__ import annotations

import os
import subprocess
import sys
from importlib import invalidate_caches
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


def _without_engine(folder: Path) -> str:
    """Keep the interpreter's installed packages except the optional native engine."""
    paths = [str(folder)]
    for index, entry in enumerate(sys.path):
        root = Path(entry).resolve()
        if any(root.glob("fluctara_engine*")):
            dependencies = folder / f"packages-{index}"
            dependencies.mkdir()
            for item in root.iterdir():
                if not item.name.startswith(("fluctara_engine", "fluctara_python-")):
                    (dependencies / item.name).symlink_to(item, target_is_directory=item.is_dir())
            root = dependencies
        paths.append(str(root))
    return os.pathsep.join(paths)


def test_partial_engine_installation_preserves_the_live_projector(tmp_path: Path) -> None:
    """Isolate the installation change from the test runner and the user's environment."""
    import coverage

    from fluctara.db.engine import sqlite_url_for_path

    env = {
        **os.environ,
        "PYTHONPATH": _without_engine(tmp_path),
        "FLUCTARA_AUTH_DB_PATH": str(tmp_path / "auth.db"),
        "FLUCTARA_DB_URL": sqlite_url_for_path(tmp_path / "app.db"),
        "FLUCTARA_RIGHTS_DB_PATH": str(tmp_path / "rights.db"),
    }
    command = [sys.executable, "-B", "-P", "-S"]
    measured = coverage.Coverage.current()
    if measured is not None:
        env["COVERAGE_FILE"] = str(measured.get_option("run:data_file"))
        command.extend(["-m", "coverage", "run", "--parallel-mode"])
    result = subprocess.run(
        [*command, __file__, str(tmp_path)], env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr


def _authorise(client: TestClient, user: str) -> str:
    """Give one test account its own plan and record consent through the privacy route."""
    from fluctara.platform.auth import create_token, get_auth_secret
    from tests.paid_membership import join_plan

    join_plan(user)
    token = create_token(user, get_auth_secret())
    grant = client.post(
        "/api/v1/privacy/consent",
        headers={"Authorization": f"Bearer {token}"},
        json={"purpose": "PUR-BIOMETRIC", "granted": True},
    )
    assert grant.status_code == 200, grant.status_code
    return token


def _payload(*, cardiac: bool) -> dict[str, Any]:
    """Build a valid frame for each socket so admission reaches the projector."""
    from fluctara.devices.frames import SignalChannel, SignalFrameFactory

    frame = SignalFrameFactory(
        stream_id="ble.hr" if cardiac else "eeg.alpha",
        source_id="sensor-1" if cardiac else "sensor-2",
        source_kind="wearable.ble" if cardiac else "eeg.headset",
        channels=[
            SignalChannel("rr", "cardiac.rr", "ms")
            if cardiac
            else SignalChannel("pz", "eeg.alpha", "uV")
        ],
        sample_rate_hz=1 if cardiac else 250,
        epoch_id="ep-1",
        simulated=True,
    ).build([[840.0, 860.0] if cardiac else [12.0, 15.0, 10.0, 8.0]], ticks=1000000000, sequence=1)
    return frame.model_dump(mode="json", by_alias=True)


def _check_new_account(client: TestClient, token: str) -> None:
    """Each endpoint must answer on the same socket after every refusal."""
    with client.websocket_connect(f"/ws/devices?token={token}") as ws:
        for command in (
            {"action": "ingest_frame", "frame": _payload(cardiac=True)},
            {"action": "configure_sensor_bus", "stream_id": "ble.hr"},
            {"action": "unplug_sensor_stream", "stream_id": "ble.hr"},
            {"action": "sensor_bus_summary"},
        ):
            ws.send_json(command)
            assert ws.receive_json() == {
                "type": "error",
                "msg": "Sensor projection engine is currently unavailable",
            }
        ws.send_json({"action": "status"})
        assert ws.receive_json() == {"type": "status", "connections": {}}

    with client.websocket_connect(f"/ws/closedloop?token={token}") as ws:
        for command in (
            {"action": "start"},
            {"action": "attach_kuramoto"},
            {"action": "unplug_sensor", "stream_id": "eeg.alpha"},
            {"action": "sensor_summary"},
            {"action": "ingest", "frame": _payload(cardiac=False)},
        ):
            ws.send_json(command)
            assert ws.receive_json() == {"type": "error", "msg": "Rust engine not available"}
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "status"


def _exercise_sockets(folder: Path) -> None:
    """Keep a reference session open as an incomplete engine becomes discoverable."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from fluctara.api.v1.privacy import router as privacy
    from fluctara.middleware.auth import AuthMiddleware
    from fluctara.middleware.ws_epoch import WebSocketEpochGuard
    from fluctara.platform.auth import get_auth_secret
    from fluctara.ws.closedloop import router as loop
    from fluctara.ws.devices import router as devices
    from tests.paid_membership import own_billing

    assert find_spec("fluctara_engine") is None
    app = FastAPI()
    app.add_middleware(AuthMiddleware, secret=get_auth_secret())
    app.add_middleware(WebSocketEpochGuard)
    for router in (privacy, loop, devices):
        app.include_router(router)
    with own_billing(folder), TestClient(app) as client:
        current = _authorise(client, "recording")
        newcomer = _authorise(client, "arriving")
        with client.websocket_connect(f"/ws/closedloop?token={current}") as ws:
            ws.send_json({"action": "attach_kuramoto"})
            assert ws.receive_json()["type"] == "kuramoto_attached"
            ws.send_json({"action": "ingest", "frame": _payload(cardiac=False)})
            admitted = ws.receive_json()
            assert admitted["type"] == "ingested" and admitted["admitted"] is True
            assert admitted["projection"]["stream_id"] == "eeg.alpha"
            ws.send_json({"action": "sensor_summary"})
            original = ws.receive_json()
            assert original["type"] == "sensor_summary"
            assert original["data"]["active_stream_count"] == 1
            assert original["data"]["streams"]["eeg.alpha"] == admitted["projection"]["channels"]
            assert original["data"]["backend"] == "python-reference-sensor-projector-v1"
            assert original["data"]["has_kuramoto"] is True

            (folder / "fluctara_engine").mkdir()
            invalidate_caches()
            spec = find_spec("fluctara_engine")
            assert spec is not None and spec.origin is None
            _check_new_account(client, newcomer)

            ws.send_json({"action": "sensor_summary"})
            assert ws.receive_json() == original


if __name__ == "__main__":
    _exercise_sockets(Path(sys.argv[1]))
