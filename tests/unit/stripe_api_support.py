# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A local server for the calls to Stripe
"""Answer the two calls that the backend makes to Stripe, over HTTP on this machine.

The installed client of Stripe sends the requests. The server reads them as Stripe does,
so a parameter that the current version of the interface no longer knows is refused.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any
from urllib.parse import parse_qsl

import stripe

CHECKOUTS = "/v1/checkout/sessions"
SUBSCRIPTIONS = "/v1/subscriptions/"
#: The parameters of a checkout that the backend uses, by the names of the current interface.
_CHECKOUT_PARAMETERS = {
    "allowed_payment_method_types",
    "cancel_url",
    "client_reference_id",
    "line_items",
    "metadata",
    "mode",
    "subscription_data",
    "success_url",
}


@dataclass(frozen=True)
class StripeCall:
    """One request as it arrived: the path, the key and the version it named, and its form."""

    path: str
    authorization: str
    version: str
    form: dict[str, str]


@dataclass
class StripeApi:
    """What the server answers next, and every call it has received."""

    checkout: dict[str, Any] = field(
        default_factory=lambda: {
            "id": "cs_test_1",
            "object": "checkout.session",
            "url": "https://checkout.stripe.com/c/pay/cs_test_1",
        }
    )
    refusal: str = ""
    calls: list[StripeCall] = field(default_factory=list)

    def answer(self, call: StripeCall) -> tuple[int, dict[str, Any]]:
        """Return the status and the document for one call."""
        unknown = sorted({name.partition("[")[0] for name in call.form} - _CHECKOUT_PARAMETERS)
        message = self.refusal
        if call.path == CHECKOUTS and unknown and not message:
            message = f"Received unknown parameter: {unknown[0]}"
        if message:
            return 400, {"error": {"type": "invalid_request_error", "message": message}}
        if call.path == CHECKOUTS:
            return 200, self.checkout
        return 200, {"id": call.path.removeprefix(SUBSCRIPTIONS), "object": "subscription"}


@contextmanager
def stripe_api() -> Iterator[StripeApi]:
    """Run the server and point the installed client at it until the block ends."""
    api = StripeApi()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            call = StripeCall(
                path=self.path,
                authorization=self.headers["Authorization"],
                version=self.headers["Stripe-Version"],
                form=dict(parse_qsl(body, keep_blank_values=True)),
            )
            api.calls.append(call)
            status, document = api.answer(call)
            payload = json.dumps(document).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    before = stripe.api_base
    stripe.api_base = f"http://127.0.0.1:{server.server_port}"
    try:
        yield api
    finally:
        stripe.api_base = before
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
