# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A local payment provider that keeps the state of paid memberships
"""Serve over HTTP what Polar keeps about each customer and how it answers a change.

The application under test calls it through its real client. The answers and the refusals
follow the published interface: a second cancellation is refused, and so is a page for a
customer that the provider does not know.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

CHECKOUT = "https://polar.sh/checkout/polar_c_1"
PORTAL = "https://polar.sh/fluctara/portal?customer_session_token=polar_cst_1"
PERIOD_END = (datetime.now(UTC) + timedelta(days=20)).replace(microsecond=0)


@dataclass
class PolarState:
    """What the provider holds about one customer, and the changes it was asked for."""

    known: bool = True
    scheduled: bool = False
    ended: bool = False
    outage: bool = False
    #: A checkout that opens is paid at once, as one that the customer finishes elsewhere.
    buys: bool = False
    subscription_id: str = "sub-1"
    portal: str = PORTAL
    product: str = "test-premium"
    period_end: datetime = PERIOD_END
    #: A change waits for this event; a test that clears it sets it again.
    answers: Event = field(default_factory=Event)
    asked: Event = field(default_factory=Event)
    #: Questions about the customer. They wait for ``readable`` and fail while ``unreadable``.
    reads: int = 0
    readable: Event = field(default_factory=Event)
    unreadable: bool = False
    #: The question with this number waits for ``answers`` and is lost then.
    lost: int = 0
    #: The question with this number is answered as things stand when it is asked, but only
    #: after ``answers``.
    slow: int = 0
    changes: list[dict[str, object]] = field(default_factory=list)
    period_start: str = "2026-12-01T00:00:00Z"
    #: Other plans that the same customer holds at the same time.
    other_plans: tuple[PolarState, ...] = ()
    #: The path and presence of bearer authentication, without retaining credentials.
    last_read: tuple[str, bool] | None = None

    def subscription(self) -> dict[str, object]:
        """Return the running subscription as the provider shows it."""
        return {
            "id": self.subscription_id,
            "product_id": self.product,
            "status": "active",
            "current_period_start": self.period_start,
            "current_period_end": self.period_end.isoformat(),
            "cancel_at_period_end": self.scheduled,
            "canceled_at": "2026-12-20T09:00:00Z" if self.scheduled else None,
            "ends_at": self.period_end.isoformat() if self.scheduled else None,
        }

    def __post_init__(self) -> None:
        """Answer at once unless a test asks for a slow provider."""
        self.answers.set()
        self.readable.set()


@contextmanager
def membership_provider(customers: Mapping[str, PolarState]) -> Iterator[str]:
    """Serve the customers, keyed by account id, and yield the address of the provider."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            """Serve a customer-state read and keep its path and authentication scheme."""
            polar = customers[self.path.split("/")[4]]
            authenticated = self.headers.get("Authorization", "").startswith("Bearer ")
            polar.last_read = (self.path, authenticated)
            polar.reads += 1
            lost, slow = polar.reads == polar.lost, polar.reads == polar.slow
            then = self._customer(polar)
            if lost or slow:
                polar.asked.set()
                polar.answers.wait(timeout=120)
            polar.readable.wait(timeout=120)
            if lost or polar.unreadable:
                self._answer(503, {"error": "ServerError"})
                return
            self._answer(200, then if slow else self._customer(polar))

        def _customer(self, polar: PolarState) -> dict[str, object]:
            """List every running plan of this customer in the order supplied."""
            subscriptions = [
                plan.subscription()
                for plan in (polar, *polar.other_plans)
                if polar.known and not plan.ended
            ]
            return {"id": "customer-1", "active_subscriptions": subscriptions}

        def do_PATCH(self) -> None:
            polar = self._subscriber()
            polar.changes.append({"path": self.path, **self._body()})
            if polar.outage:
                self._answer(500, {"error": "ServerError"})
            elif polar.scheduled:
                self._answer(403, {"error": "AlreadyCanceledSubscription"})
            else:
                polar.scheduled = True
                self._answer(200, polar.subscription())

        def do_POST(self) -> None:
            body = self._body()
            polar = customers[str(body["external_customer_id"])]
            polar.changes.append({"path": self.path, **body})
            if polar.outage:
                self._answer(500, {"error": "ServerError"})
            elif self.path == "/v1/checkouts/":
                polar.known = polar.known or polar.buys
                self._answer(201, {"url": CHECKOUT, "amount": 999, "currency": "chf"})
            elif polar.known:
                self._answer(201, {"customer_portal_url": polar.portal})
            else:
                fault = {"loc": ["body", "external_customer_id"], "type": "value_error"}
                self._answer(422, {"detail": [fault]})

        def do_DELETE(self) -> None:
            polar = self._subscriber()
            polar.changes.append({"path": self.path, "ended": True})
            polar.asked.set()
            polar.answers.wait(timeout=120)
            if polar.outage:
                self._answer(500, {"error": "ServerError"})
            elif polar.ended:
                self._answer(403, {"error": "AlreadyCanceledSubscription"})
            else:
                polar.ended = True
                self._answer(200, polar.subscription())

        def _subscriber(self) -> PolarState:
            wanted = self.path.rsplit("/", 1)[-1]
            return next(held for held in customers.values() if held.subscription_id == wanted)

        def _body(self) -> dict[str, object]:
            body: dict[str, object] = json.loads(
                self.rfile.read(int(self.headers["Content-Length"]))
            )
            return body

        def _answer(self, status: int, body: dict[str, object]) -> None:
            payload = json.dumps(body).encode()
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
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
