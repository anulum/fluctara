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


def test_mounted_rest_reports_unavailable_without_fallback(runtime: SSGFRuntime) -> None:
    """Registered account calls receive authored503; reset needs no native engine."""
    client, headers = runtime.client, runtime.headers()
    for method, path in (("post", "init"), ("post", "step"), ("get", "state"), ("get", "audio")):
        response = client.request(method, f"/api/v1/ssgf/{path}", headers=headers)
        assert response.status_code == 503
        assert response.json() == {"detail": "SSGF compiled engine is unavailable."}
    assert client.post("/api/v1/ssgf/reset", headers=headers).json() == {"status": "reset"}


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
