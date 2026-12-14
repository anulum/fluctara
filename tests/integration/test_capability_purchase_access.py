# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Purchased access across policy downgrade
"""Keep acquired asset delivery independent of current subscription policy."""

from contextlib import closing
from pathlib import Path
from typing import cast
from urllib.parse import urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.api.v1.deps import get_current_user_id
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.integration.test_purchase_access_routes import RouteHarness, _paid_session
from tests.integration.test_purchase_access_routes import routes as routes
from tests.unit.test_purchase_access import ASSET_ID


def test_acquired_file_survives_expiry_and_policy_unavailability(
    routes: RouteHarness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use real app middleware and custody after a fixture-confirmed purchase.

    Payment transport is the existing signed-event test fixture, not a provider
    sandbox receipt. Subscription persistence, policy, routing and file I/O are real.
    """
    import sqlite3

    purchased = _paid_session(routes)
    billing_path = tmp_path / "membership.db"
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_path))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_MODE", "current")
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT", "2026-01-01T00:00:00Z")
    engine = SubscriptionBilling()
    monkeypatch.setattr(billing, "_engine", engine)
    checkout = engine.create_checkout_session("account-alice", "PRO")
    assert engine.complete_checkout(checkout.session_id) is not None
    app = create_app()
    app.dependency_overrides.update(cast(FastAPI, routes.client.app).dependency_overrides)
    app.dependency_overrides.pop(get_current_user_id, None)
    headers = {
        "Authorization": f"Bearer {create_token('account-alice', _AUTH_SECRET)}",
        "X-Fluctara-Purchase-Session": str(purchased["session_token"]),
    }
    with TestClient(app, headers=headers) as client:
        base = "/api/v1/membership/capabilities"
        assert client.get(base).json()["listening"]["tier"] == "PRO"
        with closing(sqlite3.connect(billing_path)) as database, database:
            database.execute(
                "UPDATE subscriptions SET current_period_end=? WHERE user_id=?",
                ("2000-01-01T00:00:00Z", "account-alice"),
            )
        assert client.get(base).json()["listening"]["tier"] == "FREE"
        monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_MODE", "invalid")
        assert client.get(base).status_code == 503
        download = client.post(f"/api/v1/public-purchases/access/assets/{ASSET_ID}/download")
        assert download.status_code == 200, download.text
        delivered = client.get(urlparse(download.json()["download_url"]).path)
        assert delivered.status_code == 200
        assert delivered.content == routes.paid_files[ASSET_ID]
