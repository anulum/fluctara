# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometrics without a native engine
"""Exercise the installed HTTP application with no native biometrics package."""

from __future__ import annotations

import sys
from importlib.util import find_spec
from pathlib import Path


def test_all_routes_503_without_rust(tmp_path: Path) -> None:
    """Run the lab and live reading requests in one installation without native packages."""
    from fluctara.db.engine import sqlite_url_for_path
    from tests.device_python import device_path_without_engine, run_device_python

    run_device_python(
        __file__,
        str(tmp_path),
        pythonpath=device_path_without_engine(tmp_path),
        FLUCTARA_AUTH_DB_PATH=str(tmp_path / "auth.db"),
        FLUCTARA_DB_URL=sqlite_url_for_path(tmp_path / "app.db"),
        FLUCTARA_RIGHTS_DB_PATH=str(tmp_path / "rights.db"),
    )


def _exercise_biometrics(folder: Path) -> None:
    """Check request validation, consent and engine errors in the order a caller sees them."""
    assert find_spec("fluctara_engine") is None

    from fastapi.testclient import TestClient

    from fluctara.platform.auth import create_token, get_auth_secret
    from fluctara.server import create_app
    from tests.paid_membership import join_plan, own_billing

    user = "biometrics-installation"
    base = "/api/v1/biometrics"
    with own_billing(folder):
        join_plan(user)
        client = TestClient(create_app())
        client.headers["Authorization"] = f"Bearer {create_token(user, get_auth_secret())}"
        step = {"coherence": 0.5, "step": 1, "brain_hz": 10.0, "restart": True}
        demo = client.post(f"{base}/demo/step", json=step)
        assert demo.status_code == 503
        assert demo.json()["detail"] == "Rust engine not available"
        assert client.post(f"{base}/demo/step", json={**step, "rr_ms": 812.0}).status_code == 422
        denied = client.post(f"{base}/hrv/add", json={"rr_ms": 800.0})
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        grant = client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        )
        assert grant.status_code == 200
        assert client.post(f"{base}/hrv/add", json={"rr_ms": 50.0}).status_code == 422
        signal = [0.0] * 64
        pair = [0.0] * 4
        for method, route, payload in (
            ("POST", "/api/v1/biometrics/hrv/add", {"rr_ms": 800.0}),
            ("GET", "/api/v1/biometrics/hrv/analyze", None),
            ("POST", "/api/v1/biometrics/eeg/band_powers", {"signal": signal}),
            ("POST", "/api/v1/biometrics/eeg/peak_frequency", {"signal": signal}),
            ("POST", "/api/v1/biometrics/eeg/artifact_check", {"signal": signal}),
            ("POST", "/api/v1/biometrics/coherence", {"hrv_signal": pair, "eeg_signal": pair}),
            ("GET", "/api/v1/biometrics/loop/state", None),
            ("POST", "/api/v1/biometrics/loop/start", None),
            ("POST", "/api/v1/biometrics/loop/stop", None),
            ("POST", "/api/v1/biometrics/loop/adapt", {"metrics": [0.5], "time_s": 0.0}),
        ):
            response = client.request(method, route, json=payload)
            assert response.status_code == 503, (route, response.status_code)
            assert response.json()["detail"] == "Rust engine not available", route
        client.close()


if __name__ == "__main__":
    _exercise_biometrics(Path(sys.argv[1]))
