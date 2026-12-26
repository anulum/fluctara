# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the device allowance
"""A plan includes a number of connected devices, and simulated ones never count.

Health services are bound through the real connector store, and a real in-process Lab
Streaming Layer outlet stands for the opened device.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pylsl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import devices as rest_devices
from fluctara.api.v1.commerce_unavailable import MEMBERSHIP_UNAVAILABLE
from fluctara.api.v1.device_allowance import SensorSources, connected_devices, device_refusal
from fluctara.contracts.frames import SourceIdentity
from fluctara.db.engine import get_session
from fluctara.devices.catalog import DeviceType
from fluctara.health_data.connectors.core import ConnectorAccountStore
from fluctara.platform.auth import create_token, get_auth_secret
from tests.integration.test_ws_devices import _live_ble_rr_frame_payload
from tests.paid_membership import join_plan, own_billing

SERVICES = ("oura", "whoop", "withings", "polar")


@pytest.fixture
def owner(tmp_path: Path) -> Iterator[str]:
    """Name an account of its own, with sealed storage and no plan."""
    before = os.environ.get("FLUCTARA_PHI_ENCRYPTION_KEY")
    os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = uuid.uuid4().hex
    account = uuid.uuid4().hex
    try:
        with own_billing(tmp_path):
            yield account
        with get_session() as db:
            for service in SERVICES:
                ConnectorAccountStore(db).disconnect_local(account, service)
    finally:
        os.environ.pop("FLUCTARA_PHI_ENCRYPTION_KEY")
        if before is not None:
            os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = before


def _signed_in(app: FastAPI, owner: str) -> TestClient:
    """Serve the application to one account."""
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    return client


def _connect_services(client: TestClient, owner: str, services: tuple[str, ...]) -> None:
    """Store the credentials that a finished authorisation leaves behind."""
    for service in services:
        consent = client.post(
            "/api/v1/health-data/consents", json={"source": service, "scope": ["steps"]}
        )
        with get_session() as db:
            ConnectorAccountStore(db).bind(
                owner, service, consent_id=consent.json()["id"], access_token=uuid.uuid4().hex
            )


def _source(name: str, *, simulated: bool = False) -> SourceIdentity:
    """Describe the sensor that a browser frame names."""
    return SourceIdentity(source_id=name, source_kind="browser_ble", simulated=simulated)


def test_free_connects_only_simulated_devices(app: FastAPI, owner: str) -> None:
    """A health service and a real device ask for Premium; the simulation does not."""
    client = _signed_in(app, owner)
    device = {"device_type": DeviceType.OPENBCI_CYTON.value, "serial_port": "/dev/ttyUSB0"}
    for path, body in (
        ("/api/v1/health-data/oura/authorize", {"consent_id": "1"}),
        ("/api/v1/devices/connect", device),
    ):
        refused = client.post(path, json=body)
        assert refused.status_code == 402
        assert refused.json()["detail"]["code"] == "membership_required"
        assert refused.json()["detail"]["minimum_tier"] == "PREMIUM"

    opened = client.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    assert opened.status_code == 200
    closed = client.post(
        "/api/v1/devices/disconnect", json={"device_id": opened.json()["device_id"]}
    )
    assert closed.status_code == 200


def test_premium_connects_three_devices_and_pro_any_number(app: FastAPI, owner: str) -> None:
    """The fourth connection is refused until one is closed or the plan is larger."""
    client = _signed_in(app, owner)
    join_plan(owner, "PREMIUM")
    _connect_services(client, owner, SERVICES[:2])
    with get_session() as db:
        assert device_refusal(owner, db) is None

    _connect_services(client, owner, SERVICES[2:3])
    refused = client.post("/api/v1/health-data/polar/authorize", json={"consent_id": "1"})
    assert refused.status_code == 402
    assert refused.json()["detail"] == {
        "code": "device_limit_reached",
        "feature": "device_integration",
        "minimum_tier": "PRO",
        "message": (
            "Your plan connects 3 devices at a time. Disconnect one, or choose the Pro plan."
        ),
    }

    with get_session() as db:
        assert ConnectorAccountStore(db).disconnect_local(owner, SERVICES[0])
        assert device_refusal(owner, db) is None
    _connect_services(client, owner, SERVICES[:1])
    join_plan(owner, "PRO")
    with get_session() as db:
        assert connected_devices(owner, db) == 3
        assert device_refusal(owner, db) is None


def test_an_opened_device_counts_and_a_simulated_one_does_not(owner: str) -> None:
    """The count follows the connections that are open now, for their owner only."""
    name = f"allowance-{uuid.uuid4().hex}"
    outlet = pylsl.StreamOutlet(pylsl.StreamInfo(name, "EEG", 1, 100.0, pylsl.cf_float32, name))
    manager = rest_devices._lazy_manager()
    simulated = manager.connect(DeviceType.SYNTHETIC_EEG, owner=owner)
    try:
        opened = manager.connect(
            DeviceType.LSL_STREAM, owner=owner, lsl_stream_name=name, lsl_resolve_timeout_s=5.0
        )
        with get_session() as db:
            assert connected_devices(owner, db) == 1
            assert connected_devices(uuid.uuid4().hex, db) == 0
        manager.disconnect(opened["device_id"], owner=owner)
    finally:
        manager.disconnect(simulated["device_id"], owner=owner)
        manager.disconnect_physical(owner)
        del outlet
    with get_session() as db:
        assert connected_devices(owner, db) == 0


def test_a_socket_admits_the_sensors_of_the_plan_once(owner: str) -> None:
    """Frames of an admitted sensor pass, and a fourth sensor has no room."""
    join_plan(owner, "PREMIUM")
    sources = SensorSources(owner)
    for name in ("strap", "ring", "strap", "headband", "ring"):
        assert sources.refusal(_source(name)) is None
    refused = sources.refusal(_source("glove"))
    assert refused is not None
    assert (refused["type"], refused["code"]) == ("error", "device_limit_reached")
    assert sources.refusal(_source("glove")) is refused
    assert sources.refusal(_source("glove", simulated=True)) is None
    assert sources.refusal(_source("strap")) is None


def test_a_socket_without_the_plan_takes_no_sensor(owner: str, tmp_path: Path) -> None:
    """The refusal names the plan, and an unknown plan is not taken for Free."""
    refused = SensorSources(owner).refusal(_source("strap"))
    assert refused is not None
    assert (refused["code"], refused["minimum_tier"]) == ("membership_required", "PREMIUM")
    provider = {
        "POLAR_ACCESS_TOKEN": "local-provider-test",
        "POLAR_API_BASE": "http://127.0.0.1:9",
        "POLAR_PRODUCT_PREMIUM_MONTHLY": "test-premium",
    }
    with own_billing(tmp_path / "unknown", **provider):
        assert SensorSources(owner).refused_now() == {
            "type": "error",
            "code": "membership_unavailable",
            "msg": MEMBERSHIP_UNAVAILABLE,
        }


@pytest.mark.parametrize(
    ("path", "action"), [("/ws/devices", "ingest_frame"), ("/ws/closedloop", "ingest")]
)
def test_a_browser_sensor_needs_the_plan_on_both_sockets(
    app: FastAPI,
    owner: str,
    grant_biometrics: Callable[[str], None],
    path: str,
    action: str,
) -> None:
    """The reading is refused with its stream; the same sensor is admitted with a plan."""
    grant_biometrics(owner)
    client = _signed_in(app, owner)
    address = f"{path}?token={create_token(owner, get_auth_secret())}"
    frame = _live_ble_rr_frame_payload(simulated=False)
    with client.websocket_connect(address) as ws:
        ws.send_json({"action": action, "frame": frame})
        refused = ws.receive_json()
    assert (refused["type"], refused["code"]) == ("error", "membership_required")
    assert (refused["minimum_tier"], refused["stream_id"]) == ("PREMIUM", frame["stream_id"])

    join_plan(owner, "PREMIUM")
    with client.websocket_connect(address) as ws:
        ws.send_json({"action": action, "frame": frame})
        assert ws.receive_json().get("code") not in {"membership_required", "device_limit_reached"}


def test_the_device_socket_opens_a_real_device_only_with_the_plan(app: FastAPI, owner: str) -> None:
    """The refusal comes before the question for the consent, and the simulation is open."""
    client = _signed_in(app, owner)
    address = f"/ws/devices?token={create_token(owner, get_auth_secret())}"
    device = {
        "action": "connect",
        "device_type": DeviceType.OPENBCI_CYTON.value,
        "serial_port": "/dev/ttyUSB0",
    }
    with client.websocket_connect(address) as ws:
        ws.send_json(device)
        refused = ws.receive_json()
        assert (refused["type"], refused["code"]) == ("error", "membership_required")
        ws.send_json({"action": "connect", "device_type": DeviceType.SYNTHETIC_EEG.value})
        assert ws.receive_json()["type"] == "connected"

    join_plan(owner, "PREMIUM")
    with client.websocket_connect(address) as ws:
        ws.send_json(device)
        assert ws.receive_json()["code"] != "membership_required"
