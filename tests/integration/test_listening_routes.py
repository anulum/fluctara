# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Listening route tests
"""Listening admission via the real authenticated application and billing store."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

BASE = "/api/v1/membership/listening"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as c:
        c.headers["Authorization"] = f"Bearer {create_token('listener', _AUTH_SECRET)}"
        yield c


def test_allowance_retry_and_transport(client: TestClient) -> None:
    assert client.get(BASE).json()["usage"]["remaining"] == 3
    request = {"intent_id": "one", "source_key": "plan:focus", "duration_s": 1200}
    admitted = client.post(BASE + "/admissions", json=request)
    assert admitted.status_code == 200
    admission = admitted.json()["admission_id"]
    assert client.post(BASE + "/admissions", json=request).json() == admitted.json()
    assert client.get(BASE).json()["usage"]["used"] == 1
    for _ in range(2):
        assert client.post(f"{BASE}/admissions/{admission}/started").status_code == 200
    assert not client.post(f"{BASE}/admissions/{admission}/cancel").json()["cancelled"]
    for i in [2, 3]:
        assert (
            client.post(BASE + "/admissions", json={**request, "intent_id": str(i)}).status_code
            == 200
        )
    assert (
        client.post(BASE + "/admissions", json={**request, "intent_id": "four"}).status_code == 409
    )
    assert client.get(BASE).json()["usage"]["remaining"] == 0
    client.headers["Authorization"] = f"Bearer {create_token('other', _AUTH_SECRET)}"
    assert client.post(f"{BASE}/admissions/{admission}/started").status_code == 404
    assert client.get(BASE).json()["usage"]["remaining"] == 3


def test_cancel_before_start_and_request_validation(client: TestClient) -> None:
    body = {"intent_id": "i", "source_key": "plan:focus", "duration_s": 1200}
    a = client.post(BASE + "/admissions", json=body).json()["admission_id"]
    assert client.post(f"{BASE}/admissions/{a}/cancel").json()["cancelled"]
    assert client.get(BASE).json()["usage"]["used"] == 0
    assert client.post(f"{BASE}/admissions/{a}/started").status_code == 404
    for update in [{"duration_s": 0}, {"tier": "PRO"}, {"source_key": "stream:forged"}]:
        assert client.post(BASE + "/admissions", json={**body, **update}).status_code == 422
    assert client.post(BASE + "/admissions", json={**body, "duration_s": 1201}).status_code == 409
    client.headers.pop("Authorization")
    assert client.get(BASE).status_code == 401
    assert client.post(BASE + "/admissions", json=body).status_code == 401


@pytest.mark.parametrize("tier,limit", [("PREMIUM", 3600), ("PRO", 7200)])
def test_paid_duration_uses_billing_not_middleware(
    client: TestClient, tier: str, limit: int
) -> None:
    engine = billing._engine
    assert engine is not None
    checkout = engine.create_checkout_session("listener", tier)
    assert engine.complete_checkout(checkout.session_id) is not None
    status = client.get(BASE).json()
    assert status["policy"]["tier"] == tier
    assert status["usage"]["remaining"] is None
    for i in range(5):
        body = {"intent_id": str(i), "source_key": "plan:focus", "duration_s": limit}
        assert client.post(BASE + "/admissions", json=body).status_code == 200
    assert (
        client.post(BASE + "/admissions", json={**body, "duration_s": limit + 1}).status_code == 409
    )
