# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the plan check
"""Every paid route asks for its plan, and nothing else does.

The accounts buy their plan through the real demonstration checkout, so the tests read the
same billing store as the service.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.api.v1.commerce_unavailable import MEMBERSHIP_UNAVAILABLE
from fluctara.api.v1.surface_ledger import WEBSOCKET_METHOD, router_operations
from fluctara.closedloop.provider import get_coordinator
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.membership import FEATURE_GATES, PLAN_FEATURES, Tier
from fluctara.platform.paid_routes import PAID_ROUTES, paid_feature
from fluctara.ws.auth import authenticate_paid_ws
from tests.paid_membership import join_plan, own_billing

HTTP_ROUTES = [(*route, feature) for route, feature in PAID_ROUTES.items() if route[0] != "WS"]
SOCKETS = ["/ws/cymatics", "/ws/scpn", "/ws/ssgf"]
MEMBER = "plan-member"
UNREACHABLE_PROVIDER = {
    "POLAR_ACCESS_TOKEN": "local-provider-test",
    "POLAR_API_BASE": "http://127.0.0.1:9",
    "POLAR_PRODUCT_PREMIUM_MONTHLY": "test-premium",
}


@pytest.fixture
def member(app: FastAPI, tmp_path: Path) -> Iterator[TestClient]:
    """Sign in one account without a plan, on a billing store of its own."""
    with own_billing(tmp_path):
        client = TestClient(app)
        client.headers["Authorization"] = f"Bearer {create_token(MEMBER, get_auth_secret())}"
        yield client


def _concrete(template: str) -> str:
    """Fill the parameters of a route; an account parameter names the member."""
    path = re.sub(r"\{(?:path_)?user_id\}", MEMBER, template)
    return re.sub(r"\{[^}]+\}", "1", path)


def test_the_table_names_the_routes_the_service_has(app: FastAPI) -> None:
    """A renamed route cannot fall out of the table, and no open route falls into it."""
    served = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    assert {route[:2] for route in HTTP_ROUTES} <= served
    for method, path in served - set(PAID_ROUTES):
        assert paid_feature(method, _concrete(path)) is None, (method, path)
    assert {FEATURE_GATES[feature] for feature in PAID_ROUTES.values()} == {
        Tier.PREMIUM,
        Tier.PRO,
    }
    # Device integration counts connections; the free items have nothing to refuse.
    assert set(PLAN_FEATURES) - set(PAID_ROUTES.values()) == {
        "device_integration",
        *(key for key, item in PLAN_FEATURES.items() if item.minimum is Tier.FREE),
    }


@pytest.mark.parametrize(("method", "template", "feature"), HTTP_ROUTES)
def test_a_paid_route_asks_for_its_plan(
    member: TestClient, method: str, template: str, feature: str
) -> None:
    """The plan below is refused with the reason, and the plan itself is let through."""
    path, minimum = _concrete(template), FEATURE_GATES[feature]
    if minimum is Tier.PRO:
        join_plan(MEMBER, "PREMIUM")
    refused = member.request(method, path, json={})
    assert refused.status_code == 402
    assert refused.headers["cache-control"] == "no-store"
    detail = refused.json()["detail"]
    assert detail.pop("message").startswith(f"{PLAN_FEATURES[feature].title} is part of the ")
    assert detail == {
        "code": "membership_required",
        "feature": feature,
        "minimum_tier": minimum.name,
    }

    join_plan(MEMBER, minimum.name)
    assert member.request(method, path, json={}).status_code != 402
    if path.endswith("/start"):
        stop = path.removesuffix("start") + "stop"
        assert member.post(stop, json={}).status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/analytics/goals",
        "/api/v1/analytics/users/plan-member/export",
        "/api/v1/analytics/users/plan-member/sessions",
        "/api/v1/closedloop/status",
        "/api/v1/cymatics/catalogue",
        "/api/v1/cymatics/workspace",
        "/api/v1/ssgf/workspace",
    ],
)
def test_own_entries_stay_open_without_a_plan(member: TestClient, path: str) -> None:
    """Reading and exporting what a person stored never asks for a plan."""
    assert member.get(path).status_code == 200


def test_deleting_and_stopping_stay_open_without_a_plan(member: TestClient) -> None:
    """A lapsed membership cannot keep a tool running or an entry stored."""
    for path in ("/api/v1/closedloop/stop", "/api/v1/ssgf/reset", "/api/v1/scpn/reset"):
        assert member.post(path).status_code == 200
    for path in ("/api/v1/cymatics/workspace", "/api/v1/ssgf/workspace"):
        assert member.delete(path).status_code != 402


def test_an_unknown_tier_is_not_the_free_plan(app: FastAPI, tmp_path: Path) -> None:
    """A payment provider that does not answer gives 503, on a route and on a socket."""
    with own_billing(tmp_path, **UNREACHABLE_PROVIDER):
        client = TestClient(app)
        token = create_token(MEMBER, get_auth_secret())
        client.headers["Authorization"] = f"Bearer {token}"
        reply = client.get("/api/v1/ssgf/state")
        assert (reply.status_code, reply.json()["detail"]) == (503, MEMBERSHIP_UNAVAILABLE)
        assert client.get("/api/v1/ssgf/workspace").status_code == 200
        with client.websocket_connect(f"/ws/ssgf?token={token}") as socket:
            assert socket.receive_json() == {
                "type": "error",
                "code": "membership_unavailable",
                "msg": MEMBERSHIP_UNAVAILABLE,
            }
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_json()
        assert closed.value.code == 1013


@pytest.mark.parametrize("path", SOCKETS)
def test_a_paid_socket_names_the_plan_before_it_closes(member: TestClient, path: str) -> None:
    """The refusal is readable, and the plan opens the same socket."""
    feature = PAID_ROUTES["WS", path]
    address = f"{path}?token={create_token(MEMBER, get_auth_secret())}"
    with member.websocket_connect(address) as socket:
        frame = socket.receive_json()
        assert frame.pop("msg").startswith(PLAN_FEATURES[feature].title)
        assert frame == {
            "type": "error",
            "code": "membership_required",
            "feature": feature,
            "minimum_tier": FEATURE_GATES[feature].name,
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 1008

    join_plan(MEMBER)
    with member.websocket_connect(address) as socket:
        socket.send_json({"action": "no-such-action"})
        assert socket.receive_json().get("code") != "membership_required"


def test_a_paid_socket_missing_from_the_table_opens_for_nobody(tmp_path: Path) -> None:
    """A forgotten table entry is an error, and never a feature that is free by mistake."""
    forgetful = FastAPI()

    @forgetful.websocket("/ws/forgotten")
    async def stream(ws: WebSocket) -> None:
        await authenticate_paid_ws(ws)

    address = f"/ws/forgotten?token={create_token(MEMBER, get_auth_secret())}"
    client = TestClient(forgetful)
    with (
        own_billing(tmp_path),
        pytest.raises(LookupError, match="/ws/forgotten is not in the table"),
        client.websocket_connect(address) as socket,
    ):
        socket.receive_json()


@pytest.mark.parametrize("query", ["", "?token=not-a-token"])
def test_every_socket_refuses_a_caller_who_is_not_signed_in(app: FastAPI, query: str) -> None:
    """Each socket that the service has closes before it accepts, whatever feature it runs."""
    client = TestClient(app)
    sockets = [
        operation.path
        for operation in router_operations(app)
        if operation.method == WEBSOCKET_METHOD
    ]
    assert {path for method, path in PAID_ROUTES if method == WEBSOCKET_METHOD} < set(sockets)
    for path in sockets:
        with (
            pytest.raises(WebSocketDisconnect) as closed,
            client.websocket_connect(_concrete(path) + query),
        ):
            pytest.fail(f"{path} accepted the connection")
        assert closed.value.code == 1008, path


def test_the_demonstration_loop_is_open_and_the_own_loop_is_paid(member: TestClient) -> None:
    """The socket stays open after the refusal, because the demonstration needs no plan."""
    address = f"/ws/closedloop?token={create_token(MEMBER, get_auth_secret())}"
    with member.websocket_connect(address) as socket:
        for wrong in ({"demo": 1}, {"command_generation": "yes"}):
            socket.send_json({"action": "start", **wrong})
            assert "must be true or false" in socket.receive_json()["msg"]
        socket.send_json({"action": "start"})
        refused = socket.receive_json()
        assert (refused["code"], refused["feature"]) == ("membership_required", "tab:biofeedback")
        socket.send_json({"action": "start", "demo": True})
        assert socket.receive_json().get("code") != "membership_required"
        socket.send_json({"action": "stop"})


def test_a_running_loop_ends_with_the_membership(member: TestClient, tmp_path: Path) -> None:
    """The next reading after the end of the plan is refused, and the loop is gone."""
    join_plan(MEMBER)
    ended = tmp_path / "ended"
    ended.mkdir()
    address = f"/ws/closedloop?token={create_token(MEMBER, get_auth_secret())}"
    with member.websocket_connect(address) as socket:
        socket.send_json({"action": "start"})
        assert socket.receive_json()["type"] == "started"
        socket.send_json({"action": "ingest", "data": {}})
        assert socket.receive_json() == {"type": "ingested", "event": None}

        with own_billing(ended):  # the store of an account whose membership is over
            socket.send_json({"action": "ingest", "data": {}})
            refused = socket.receive_json()
        assert (refused["code"], refused["feature"]) == ("membership_required", "tab:biofeedback")
    assert not get_coordinator(MEMBER).is_running


def test_the_enterprise_allowlist_opens_the_paid_features(tmp_path: Path) -> None:
    """The operator's list is read when the service starts, so a new process reads it."""
    script = (
        "from fluctara.api.v1.plan_access import account_tier\n"
        "print(account_tier('listed').name, account_tier('other').name)"
    )
    environment = {
        **os.environ,
        "FLUCTARA_ENTERPRISE_USERS": "listed",
        "FLUCTARA_BILLING_DB_PATH": str(tmp_path / "billing.db"),
        "FLUCTARA_AUTH_DB_PATH": str(tmp_path / "auth.db"),
    }
    done = subprocess.run(
        [sys.executable, "-c", script], env=environment, capture_output=True, text=True, check=True
    )
    assert done.stdout.split()[-2:] == ["ENTERPRISE", "FREE"]
