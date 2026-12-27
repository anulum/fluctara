# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — REST and WebSocket driver failures
"""Use the full application with incomplete BrainFlow installations."""

from __future__ import annotations

import json
import sys
from contextlib import ExitStack
from pathlib import Path

import pytest

from tests.device_driver_installation import INSTALLATIONS, check_installation


@pytest.mark.parametrize("installation", INSTALLATIONS)
def test_driver_refusals_through_both_interfaces(tmp_path: Path, installation: str) -> None:
    """Keep driver diagnostics in the server logs and explain version refusals to callers."""
    from fluctara.db.engine import sqlite_url_for_path

    output = check_installation(
        tmp_path,
        installation,
        __file__,
        driver="brainflow",
        timeout=120,
        FLUCTARA_DB_URL=sqlite_url_for_path(tmp_path / "service.db"),
        FLUCTARA_RIGHTS_DB_PATH=str(tmp_path / "rights.db"),
        FLUCTARA_LOCAL_HARDWARE_ENABLED="true",
        FLUCTARA_LOG_FORMAT="json",
        FLUCTARA_LOG_LEVEL="WARNING",
    )
    # Check the actual structured server logs from both routes. A version
    # refusal is an expected response, not a driver startup failure.
    logs = [
        json.loads(line) for line in output.splitlines() if "device connect unavailable" in line
    ]
    if installation == "unversioned":
        assert not logs
    else:
        assert sorted(record["logger"] for record in logs) == [
            "fluctara.api.v1.devices",
            "fluctara.ws.devices",
        ]
        reason = (
            "brainflow unusable" if installation == "missing-library" else "brainflow not installed"
        )
        for record in logs:
            assert record["level"] == "warning"
            assert reason in record["event"]
            assert record["event"].count("pip install") == 1
            assert "pip install -e '.[devices]'" in record["event"]
            assert str(tmp_path) not in record["event"]


def _check_service(installation: str, folder: Path) -> None:
    """Exercise descriptor registration, consent and refusal in a fresh interpreter."""
    from fastapi.testclient import TestClient

    from fluctara.api.v1.privacy import reset_rights_store
    from fluctara.db.engine import service_engine_cleanup
    from fluctara.devices.neuro.brainflow_adapter import AUDITED_BRAINFLOW_VERSION
    from fluctara.platform.auth import ACCESS_COOKIE, create_token, get_auth_secret
    from fluctara.server import create_app
    from tests.paid_membership import join_plan, own_billing

    owner = "cyton-owner"
    with ExitStack() as cleanup:
        cleanup.callback(service_engine_cleanup())
        cleanup.callback(reset_rights_store)
        cleanup.enter_context(own_billing(folder))
        join_plan(owner)
        client = TestClient(create_app())
        cleanup.callback(client.close)
        token = create_token(owner, get_auth_secret())
        client.headers["Authorization"] = f"Bearer {token}"
        grant = client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-DEVICE", "granted": True}
        )
        assert grant.is_success, grant.text
        fixture = Path(__file__).parents[1] / "fixtures" / "capability_descriptor_v1_examples.json"
        device = json.loads(fixture.read_text(encoding="utf-8"))["known"]
        device["identity"]["catalogue_type"] = "openbci_cyton"
        device["permissions"][0]["scope"] = "serial sensor input"
        registered = client.post("/api/v1/capabilities/devices", json=device)
        assert registered.is_success, registered.text
        request = {
            "device_type": "openbci_cyton",
            "serial_port": str(folder / "no-board"),
            "discovery_device_id": device["descriptor_id"],
        }
        if installation == "unversioned":
            status = 400
            message = (
                "OpenBCI Cyton was not opened: its units were audited against BrainFlow "
                f"{AUDITED_BRAINFLOW_VERSION}, and the installed BrainFlow version is unknown."
            )
        else:
            status = 503
            message = "The device could not be connected right now. Please try again later."
        response = client.post("/api/v1/devices/connect", json=request)
        assert (response.status_code, response.json()) == (status, {"detail": message})
        assert client.get("/api/v1/devices/status").json() == {"connections": {}}
        with client.websocket_connect(
            "/ws/devices", headers={"cookie": f"{ACCESS_COOKIE}={token}"}
        ) as socket:
            socket.send_json({"action": "connect", **request})
            assert socket.receive_json() == {"type": "error", "msg": message}
            socket.send_json({"action": "status"})
            assert socket.receive_json() == {"type": "status", "connections": {}}


if __name__ == "__main__":
    _check_service(sys.argv[1], Path(sys.argv[2]))
