# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the Polar transport over real loopback HTTP.
"""Drive the Polar adapter directly against a loopback server, not a mocked client.

Every positive path here is real HTTP through httpx; only the transport-failure
case uses an unroutable address, so a refusal is never manufactured by a mock.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any
from urllib.parse import urlsplit

import pytest

from fluctara.billing.polar_provider import PolarProvider, load_polar_products
from fluctara.billing.provider_contracts import BillingInterval, BillingProviderError
from fluctara.platform.membership import Tier

PRODUCTS = {
    (Tier.PREMIUM, BillingInterval.MONTHLY): "product-premium-monthly",
    (Tier.PRO, BillingInterval.MONTHLY): "product-pro-monthly",
}

CHECKOUT_OK = {"url": "https://polar.sh/checkout/abc", "amount": 999, "currency": "CHF"}


@contextmanager
def _server(
    *, status: int = 200, body: bytes, content_type: str = "application/json"
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Serve one fixed response and record what was asked for."""
    seen: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            seen.append(
                {
                    "method": "POST",
                    "path": self.path,
                    "authorization": self.headers.get("Authorization"),
                    "body": json.loads(self.rfile.read(length)) if length else None,
                }
            )
            self._respond()

        def do_GET(self) -> None:
            seen.append(
                {
                    "method": "GET",
                    "path": self.path,
                    "authorization": self.headers.get("Authorization"),
                }
            )
            self._respond()

        def do_PATCH(self) -> None:
            length = int(self.headers["Content-Length"])
            sent = json.loads(self.rfile.read(length))
            seen.append({"method": "PATCH", "path": self.path, "body": sent})
            self._respond()

        def do_DELETE(self) -> None:
            seen.append({"method": "DELETE", "path": self.path})
            self._respond()

        def _respond(self) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
        assert not thread.is_alive()


def _provider(base: str, *, token: str | None = "local-token") -> PolarProvider:
    return PolarProvider(token=token, api_base=base, products=dict(PRODUCTS))


class TestLoadPolarProducts:
    def test_reads_only_the_variables_that_are_set(self) -> None:
        products = load_polar_products(
            {"POLAR_PRODUCT_PREMIUM_MONTHLY": "p1", "POLAR_PRODUCT_PRO_YEARLY": ""}
        )
        assert products == {(Tier.PREMIUM, BillingInterval.MONTHLY): "p1"}

    def test_an_empty_environment_configures_nothing(self) -> None:
        assert load_polar_products({}) == {}


class TestPolarProviderConfiguration:
    def test_needs_both_a_token_and_a_product(self) -> None:
        assert PolarProvider(token="t", api_base="http://x", products=dict(PRODUCTS)).configured
        assert not PolarProvider(
            token=None, api_base="http://x", products=dict(PRODUCTS)
        ).configured
        assert not PolarProvider(token="t", api_base="http://x", products={}).configured

    def test_exposes_the_product_map_it_was_built_with(self) -> None:
        assert _provider("http://x").products == PRODUCTS

    def test_strips_a_trailing_slash_from_the_api_base(self) -> None:
        with _server(body=json.dumps(CHECKOUT_OK).encode()) as (base, seen):
            _provider(base + "/").create_checkout(
                user_id="u1",
                tier=Tier.PREMIUM,
                interval=BillingInterval.MONTHLY,
                local_session_id="s1",
                success_url="",
                cancel_url="",
            )
        assert seen[0]["path"] == "/v1/checkouts/"

    def test_an_unconfigured_token_refuses_before_any_call(self) -> None:
        with pytest.raises(BillingProviderError, match="access token is not configured"):
            _provider("http://127.0.0.1:1", token=None).customer_subscription("u1")


class TestPolarCheckout:
    def test_returns_the_price_the_provider_quoted(self) -> None:
        with _server(body=json.dumps(CHECKOUT_OK).encode()) as (base, seen):
            quote = _provider(base).create_checkout(
                user_id="u1",
                tier=Tier.PREMIUM,
                interval=BillingInterval.MONTHLY,
                local_session_id="local-1",
                success_url="https://example.test/ok",
                cancel_url="https://example.test/no",
            )
        assert (quote.url, quote.amount_minor, quote.currency) == (
            "https://polar.sh/checkout/abc",
            999,
            "chf",
        )
        body = seen[0]["body"]
        assert body["products"] == ["product-premium-monthly"]
        assert body["external_customer_id"] == "u1"
        assert body["success_url"] == "https://example.test/ok"
        assert body["return_url"] == "https://example.test/no"
        assert body["metadata"] == {
            "fluctara_session_id": "local-1",
            "user_id": "u1",
            "tier": "PREMIUM",
            "interval": "monthly",
        }
        assert body["allow_discount_codes"] is False
        assert seen[0]["authorization"] == "Bearer local-token"

    def test_empty_redirects_fall_back_to_the_declared_defaults(self) -> None:
        with _server(body=json.dumps(CHECKOUT_OK).encode()) as (base, seen):
            _provider(base).create_checkout(
                user_id="u1",
                tier=Tier.PREMIUM,
                interval=BillingInterval.MONTHLY,
                local_session_id="s1",
                success_url="",
                cancel_url="",
            )
        assert urlsplit(seen[0]["body"]["success_url"]).hostname == "app.fluctara.com"
        assert urlsplit(seen[0]["body"]["return_url"]).hostname == "app.fluctara.com"

    def test_an_unconfigured_product_refuses_rather_than_charging_another(self) -> None:
        with pytest.raises(BillingProviderError, match="product is not configured for PRO"):
            _provider("http://127.0.0.1:1").create_checkout(
                user_id="u1",
                tier=Tier.PRO,
                interval=BillingInterval.YEARLY,
                local_session_id="s1",
                success_url="",
                cancel_url="",
            )

    def test_a_transport_failure_refuses_the_checkout(self) -> None:
        with pytest.raises(BillingProviderError, match="could not be created"):
            _provider("http://127.0.0.1:1").create_checkout(
                user_id="u1",
                tier=Tier.PREMIUM,
                interval=BillingInterval.MONTHLY,
                local_session_id="s1",
                success_url="",
                cancel_url="",
            )

    def test_a_rejected_request_refuses_the_checkout(self) -> None:
        with (
            _server(status=402, body=b'{"detail":"declined"}') as (base, _),
            pytest.raises(BillingProviderError, match="could not be created"),
        ):
            _provider(base).create_checkout(
                user_id="u1",
                tier=Tier.PREMIUM,
                interval=BillingInterval.MONTHLY,
                local_session_id="s1",
                success_url="",
                cancel_url="",
            )

    @pytest.mark.parametrize(
        ("body", "match"),
        [
            (b"not json at all", "response is invalid"),
            (b'["a","list"]', "response is invalid"),
            (b"{}", "did not include a URL"),
            (b'{"url":""}', "did not include a URL"),
            (b'{"url":123,"amount":1,"currency":"chf"}', "did not include a URL"),
            (b'{"url":"https://p/x","currency":"chf"}', "valid price quote"),
            (b'{"url":"https://p/x","amount":"999","currency":"chf"}', "valid price quote"),
            (b'{"url":"https://p/x","amount":true,"currency":"chf"}', "valid price quote"),
            (b'{"url":"https://p/x","amount":-1,"currency":"chf"}', "valid price quote"),
            (b'{"url":"https://p/x","amount":1,"currency":"ch"}', "valid price quote"),
            (b'{"url":"https://p/x","amount":1,"currency":"ch1"}', "valid price quote"),
            (b'{"url":"https://p/x","amount":1}', "valid price quote"),
        ],
    )
    def test_an_unusable_response_never_becomes_a_persisted_price(
        self, body: bytes, match: str
    ) -> None:
        with _server(body=body) as (base, _), pytest.raises(BillingProviderError, match=match):
            _provider(base).create_checkout(
                user_id="u1",
                tier=Tier.PREMIUM,
                interval=BillingInterval.MONTHLY,
                local_session_id="s1",
                success_url="",
                cancel_url="",
            )

    def test_a_zero_price_quote_is_honoured(self) -> None:
        """Explicit 0.00 is a real quote and must not be refused as missing."""
        body = json.dumps({"url": "https://p/x", "amount": 0, "currency": "CHF"}).encode()
        with _server(body=body) as (base, _):
            quote = _provider(base).create_checkout(
                user_id="u1",
                tier=Tier.PREMIUM,
                interval=BillingInterval.MONTHLY,
                local_session_id="s1",
                success_url="",
                cancel_url="",
            )
        assert quote.amount_minor == 0


class TestPolarCustomerSubscription:
    def _state(self, subscriptions: list[Any]) -> bytes:
        """Build customer state; the list is deliberately untyped so a
        non-object entry can be sent exactly as a provider might send it."""
        return json.dumps({"id": "cus_1", "active_subscriptions": subscriptions}).encode()

    def test_resolves_the_highest_recognised_tier(self) -> None:
        body = self._state(
            [
                {"id": "sub_premium", "product_id": "product-premium-monthly", "status": "active"},
                {"id": "sub_pro", "product_id": "product-pro-monthly", "status": "active"},
                {"id": "sub_other", "product_id": "someone-elses-product"},
            ]
        )
        with _server(body=body) as (base, seen):
            record = _provider(base).customer_subscription("u1")
        assert record is not None
        assert record["subscription_id"] == "sub_pro"
        assert record["tier"] == "PRO"
        assert record["interval"] == "monthly"
        assert record["stripe_customer_id"] == "cus_1"
        assert record["user_id"] == "u1"
        assert seen[0]["path"] == "/v1/customers/external/u1/state"

    def test_tier_precedence_does_not_depend_on_provider_ordering(self) -> None:
        """A lower tier listed after a higher one must not displace it."""
        body = self._state(
            [
                {"id": "sub_pro", "product_id": "product-pro-monthly", "status": "active"},
                {"id": "sub_premium", "product_id": "product-premium-monthly"},
            ]
        )
        with _server(body=body) as (base, _):
            record = _provider(base).customer_subscription("u1")
        assert record is not None
        assert record["subscription_id"] == "sub_pro"
        assert record["tier"] == "PRO"

    def test_percent_encodes_an_awkward_account_identifier(self) -> None:
        with _server(body=self._state([])) as (base, seen):
            _provider(base).customer_subscription("a/b c")
        assert seen[0]["path"] == "/v1/customers/external/a%2Fb%20c/state"

    def test_an_unknown_customer_is_absence_not_failure(self) -> None:
        with _server(status=404, body=b'{"detail":"not found"}') as (base, _):
            assert _provider(base).customer_subscription("u1") is None

    def test_no_recognised_product_resolves_to_no_membership(self) -> None:
        body = self._state([{"id": "s", "product_id": "someone-elses-product"}, "not-a-dict"])
        with _server(body=body) as (base, _):
            assert _provider(base).customer_subscription("u1") is None

    def test_a_subscription_without_a_string_product_is_ignored(self) -> None:
        body = self._state([{"id": "s", "product_id": 42}])
        with _server(body=body) as (base, _):
            assert _provider(base).customer_subscription("u1") is None

    def test_a_yearly_product_reports_a_yearly_interval(self) -> None:
        provider = PolarProvider(
            token="t",
            api_base="",
            products={(Tier.PREMIUM, BillingInterval.YEARLY): "product-premium-yearly"},
        )
        body = self._state([{"id": "s", "product_id": "product-premium-yearly"}])
        with _server(body=body) as (base, _):
            provider._api_base = base
            record = provider.customer_subscription("u1")
        assert record is not None
        assert record["interval"] == "yearly"

    @pytest.mark.parametrize(
        ("body", "match"),
        [
            (b"not json", "invalid customer state"),
            (b'["list"]', "invalid customer state"),
            (b'{"active_subscriptions":{}}', "invalid customer subscriptions"),
            (b"{}", "invalid customer subscriptions"),
        ],
    )
    def test_a_malformed_state_refuses_instead_of_reading_as_free(
        self, body: bytes, match: str
    ) -> None:
        """A provider contract failure must never present a paying account as Free."""
        with _server(body=body) as (base, _), pytest.raises(BillingProviderError, match=match):
            _provider(base).customer_subscription("u1")

    def test_a_rejected_state_request_refuses(self) -> None:
        with (
            _server(status=500, body=b"boom") as (base, _),
            pytest.raises(BillingProviderError, match="could not be loaded"),
        ):
            _provider(base).customer_subscription("u1")

    def test_a_transport_failure_refuses(self) -> None:
        with pytest.raises(BillingProviderError, match="could not be loaded"):
            _provider("http://127.0.0.1:1").customer_subscription("u1")


class TestPolarCustomerPortal:
    def test_the_address_of_the_page_is_returned(self) -> None:
        with _server(status=201, body=b'{"customer_portal_url":"https://polar.sh/p"}') as (base, _):
            assert _provider(base).customer_portal("u1", "https://a.test/m") == "https://polar.sh/p"

    def test_an_unknown_customer_has_no_page(self) -> None:
        body = b'{"detail":[{"loc":["body","external_customer_id"],"msg":"unknown"}]}'
        with _server(status=422, body=body) as (base, _):
            assert _provider(base).customer_portal("u1", "https://a.test/m") is None

    @pytest.mark.parametrize(
        ("status", "body", "match"),
        [
            (422, b'{"detail":[{"loc":["body","return_url"]}]}', "could not be opened"),
            (422, b'{"detail":[]}', "could not be opened"),
            (422, b"[]", "could not be opened"),
            (422, b"not json", "could not be opened"),
            (500, b"boom", "could not be opened"),
            (201, b"not json", "could not be opened"),
            (201, b"[]", "no address"),
            (201, b'{"customer_portal_url":""}', "no address"),
        ],
    )
    def test_every_other_answer_is_a_failure(self, status: int, body: bytes, match: str) -> None:
        with (
            _server(status=status, body=body) as (base, _),
            pytest.raises(BillingProviderError, match=match),
        ):
            _provider(base).customer_portal("u1", "https://a.test/m")

    def test_a_transport_failure_refuses(self) -> None:
        with pytest.raises(BillingProviderError, match="could not be opened"):
            _provider("http://127.0.0.1:1").customer_portal("u1", "https://a.test/m")


class TestPolarScheduleCancellation:
    def test_the_end_of_the_period_is_scheduled(self) -> None:
        with _server(body=b"{}") as (base, seen):
            assert _provider(base).schedule_cancellation("sub/1") is True
        assert seen == [
            {
                "method": "PATCH",
                "path": "/v1/subscriptions/sub%2F1",
                "body": {"cancel_at_period_end": True},
            }
        ]

    def test_an_unknown_subscription_is_not_scheduled(self) -> None:
        with _server(status=404, body=b"{}") as (base, _):
            assert _provider(base).schedule_cancellation("sub_missing") is False

    def test_an_end_that_is_already_scheduled_is_success(self) -> None:
        with _server(status=403, body=b'{"error":"AlreadyCanceledSubscription"}') as (base, _):
            assert _provider(base).schedule_cancellation("sub_1") is True

    @pytest.mark.parametrize(
        ("status", "body"),
        [
            (403, b'{"error":"InactiveSubscription"}'),
            (403, b"not json"),
            (403, b'["AlreadyCanceledSubscription"]'),
            (409, b'{"error":"AlreadyCanceledSubscription"}'),
            (500, b"boom"),
        ],
    )
    def test_every_other_refusal_is_a_failure(self, status: int, body: bytes) -> None:
        with (
            _server(status=status, body=body) as (base, _),
            pytest.raises(BillingProviderError, match="could not be canceled"),
        ):
            _provider(base).schedule_cancellation("sub_1")

    def test_a_transport_failure_refuses(self) -> None:
        with pytest.raises(BillingProviderError, match="could not be canceled"):
            _provider("http://127.0.0.1:1").schedule_cancellation("sub_1")


class TestPolarRevokeSubscription:
    def test_an_accepted_revocation_reports_success(self) -> None:
        with _server(body=b"{}") as (base, seen):
            assert _provider(base).revoke_subscription("sub_1") is True
        assert seen[0]["method"] == "DELETE"
        assert seen[0]["path"] == "/v1/subscriptions/sub_1"

    def test_an_unknown_subscription_is_not_a_revocation(self) -> None:
        with _server(status=404, body=b"{}") as (base, _):
            assert _provider(base).revoke_subscription("sub_missing") is False

    def test_a_subscription_that_has_ended_is_success(self) -> None:
        with _server(status=403, body=b'{"error":"AlreadyCanceledSubscription"}') as (base, _):
            assert _provider(base).revoke_subscription("sub_1") is True

    def test_a_rejected_revocation_refuses(self) -> None:
        with (
            _server(status=500, body=b"boom") as (base, _),
            pytest.raises(BillingProviderError, match="could not be canceled"),
        ):
            _provider(base).revoke_subscription("sub_1")

    def test_a_transport_failure_refuses(self) -> None:
        with pytest.raises(BillingProviderError, match="could not be canceled"):
            _provider("http://127.0.0.1:1").revoke_subscription("sub_1")
