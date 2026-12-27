# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability and native renderer availability
"""A commercial operation allowance cannot manufacture a missing native renderer."""

import os
import subprocess
import sys
from pathlib import Path


def test_enterprise_operation_refuses_unavailable_native_import(tmp_path: Path) -> None:
    """Run the real app in an isolated interpreter with the native import unavailable.

    The import fault is injected before application startup; no route, response
    or synthesis function is replaced. This qualifies failure handling only.
    """
    script = """
import io
import sys
import wave
sys.modules["fluctara_engine"] = None
from fastapi.testclient import TestClient
from fluctara.server import create_app, _AUTH_SECRET
from fluctara.platform.auth import create_token
with TestClient(create_app()) as client:
    client.headers["Authorization"] = "Bearer " + create_token("renderer-review", _AUTH_SECRET)
    eligible = client.get("/api/v1/membership/capabilities/studio.generator.render")
    assert eligible.status_code == 200
    assert eligible.json()["effect"] == "allow"
    fallback = client.post(
        "/api/v1/audio/chaos",
        json={"duration_s": 0.1},
        headers={"Idempotency-Key": "fallback-chaos"},
    )
    assert fallback.status_code == 200
    assert fallback.headers["x-capability-id"] == "studio.generator.render"
    assert fallback.content.startswith(b"RIFF")
    with wave.open(io.BytesIO(fallback.content), "rb") as audio:
        assert audio.getnframes() > 0
        assert audio.readframes(1)
    response = client.post(
        "/api/v1/audio/generative",
        json={"duration_s": 0.1},
        headers={"Idempotency-Key": "unavailable-generative"},
    )
    assert response.status_code == 503, response.status_code
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["x-fluctara-operation-state"] == "released"
    assert response.json() == {
        "detail": "The audio engine cannot render this request right now. Please try again later."
    }
    assert not response.content.startswith(b"RIFF")
"""
    environment = {
        **os.environ,
        "FLUCTARA_GENERATIVE_MODEL_PATH": str(tmp_path / "operator-configured.onnx"),
        "FLUCTARA_ENTERPRISE_USERS": "renderer-review",
        "FLUCTARA_CAPABILITY_POLICY_MODE": "current",
        "FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT": "2026-01-01T00:00:00Z",
        "FLUCTARA_AUTH_DB_PATH": str(tmp_path / "auth.db"),
        "FLUCTARA_BILLING_DB_PATH": str(tmp_path / "billing.db"),
        "FLUCTARA_PHI_ENCRYPTION_KEY": "synthetic-renderer-availability-key",
    }
    result = subprocess.run(
        [sys.executable, "-c", script], env=environment, capture_output=True, text=True, timeout=300
    )
    assert result.returncode == 0, result.stderr
