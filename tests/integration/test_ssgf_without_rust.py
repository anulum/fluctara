# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF missing-extension runtime test
"""Exercise the actual compiled-unavailable installation through public surfaces."""

from __future__ import annotations

from importlib.util import find_spec

import pytest

from fluctara.scpn.ssgf import SSGFBridge
from fluctara.scpn.ssgf_contract import SSGFUnavailable
from tests.integration.ssgf_runtime_support import SSGFRuntime
from tests.integration.ssgf_runtime_support import runtime as runtime

pytestmark = pytest.mark.skipif(
    find_spec("fluctara_engine") is not None,
    reason="actual Python-only installation required",
)


def test_constructor_fails_closed_when_the_compiled_engine_is_absent() -> None:
    """Public construction reports typed availability without a replacement engine."""
    with pytest.raises(SSGFUnavailable, match="SSGF compiled engine is unavailable"):
        SSGFBridge()


@pytest.mark.usefixtures("pro_members")
def test_mounted_rest_reports_unavailable_without_fallback(runtime: SSGFRuntime) -> None:
    """Registered account calls receive authored503; reset needs no native engine."""
    client, headers = runtime.client, runtime.headers()
    for method, path in (("post", "init"), ("post", "step"), ("get", "state"), ("get", "audio")):
        response = client.request(method, f"/api/v1/ssgf/{path}", headers=headers)
        assert response.status_code == 503
        assert response.json() == {"detail": "SSGF compiled engine is unavailable."}
    assert client.post("/api/v1/ssgf/reset", headers=headers).json() == {"status": "reset"}


@pytest.mark.usefixtures("pro_members")
def test_socket_reports_unavailable_and_keeps_protocol_usable(runtime: SSGFRuntime) -> None:
    """The real Python-only socket classifies absence and still accepts reset."""
    with runtime.client.websocket_connect(runtime.websocket_url()) as ws:
        ws.send_json({"action": "init"})
        assert ws.receive_json() == {
            "type": "error",
            "code": "native_unavailable",
            "msg": "SSGF compiled engine is unavailable.",
        }
        ws.send_json({"action": "reset"})
        assert ws.receive_json() == {"type": "reset"}
        ws.send_json({"action": "audio"})
        assert ws.receive_json()["code"] == "not_initialized"


@pytest.mark.usefixtures("pro_members")
def test_saved_controls_remain_usable_without_native_geometry(runtime: SSGFRuntime) -> None:
    """Actual Python-only accounts persist exact controls without invented geometry."""
    client, headers = runtime.client, runtime.headers()
    path = "/api/v1/ssgf/workspace"
    controls = {
        "schema_version": "fluctara.ssgf.workspace.v1",
        "n": 16,
        "lr_z": 0.01,
        "n_micro": 2,
        "noise_amp": 0.02,
        "pgbo_enabled": True,
        "seed_decimal": "18446744073709551615",
        "n_outer": 2,
    }
    assert client.get(path, headers=headers).json()["preferences"] is None
    saved = client.put(path, headers=headers, json=controls)
    assert saved.status_code == 200
    assert saved.json()["preferences"] == controls
    assert saved.json()["geometry_persisted"] is False
    assert client.get(path, headers=runtime.headers(1)).json()["preferences"] is None
    assert client.post("/api/v1/ssgf/init", headers=headers).status_code == 503
    assert client.get(path, headers=headers).json() == saved.json()
    assert client.delete(path, headers=headers).json() == {"deleted": True}
    assert client.get(path, headers=headers).json()["preferences"] is None
