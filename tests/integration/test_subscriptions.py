# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Subscription reconciliation integration
"""Exercise provider HTTP reconciliation against retained local billing history."""

import json
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from fluctara.billing.listening_policy import listening_policy
from fluctara.billing.subscriptions import BillingProviderError, SubscriptionBilling
from fluctara.platform import user_store_provider


@pytest.mark.parametrize("status", [200, 404, 503])
@pytest.mark.parametrize("granted", [False, True])
def test_provider_reconciliation_cannot_revive_local_subscription(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int, granted: bool
) -> None:
    """Provider absence or outage cannot revive history; independent grants stay valid."""

    class AbsentCustomer(BaseHTTPRequestHandler):
        """Serve controlled provider absence through the real HTTP adapter boundary."""

        def do_GET(self) -> None:
            """Return absent subscription state or a controlled provider outage."""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"active_subscriptions": []}).encode())

        def log_message(self, format: str, *args: object) -> None:
            """Keep synthetic authorization headers and fixture access logs out of output."""

    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS", raising=False)
    monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", raising=False)
    user_store_provider.reset_user_store()
    server = ThreadingHTTPServer(("127.0.0.1", 0), AbsentCustomer)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        user = user_store_provider.get_user_store().create_user(
            "member@example.test", "Member", "test"
        )
        local = SubscriptionBilling()
        checkout = local.create_checkout_session(user.id, "PREMIUM")
        assert local.complete_checkout(checkout.session_id) is not None
        assert listening_policy(local, user.id).tier == "PREMIUM"
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            original = db.execute("SELECT * FROM subscriptions").fetchall()
        monkeypatch.setenv("POLAR_ACCESS_TOKEN", "synthetic-local-provider")
        monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "synthetic-product")
        monkeypatch.setenv("POLAR_API_BASE", f"http://127.0.0.1:{server.server_port}")
        if granted:
            monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", user.email)
        current = SubscriptionBilling()
        if status == 503:
            with pytest.raises(BillingProviderError):
                current.get_subscription(user.id)
            if granted:
                assert listening_policy(current, user.id).tier == "ENTERPRISE"
                assert current.user_tier(user.id) == "ENTERPRISE"
            else:
                with pytest.raises(BillingProviderError):
                    listening_policy(current, user.id)
                with pytest.raises(BillingProviderError):
                    current.user_tier(user.id)
        else:
            resolved = current.get_subscription(user.id)
            if granted:
                assert resolved is not None and resolved.get("source") == "granted_access"
            else:
                assert resolved is None
            assert listening_policy(current, user.id).tier == ("ENTERPRISE" if granted else "FREE")
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            assert db.execute("SELECT * FROM subscriptions").fetchall() == original
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
        user_store_provider.reset_user_store()
