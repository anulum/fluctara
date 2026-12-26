# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — JSON Unicode Request-Boundary Integration Tests
"""Request-boundary refusal of unpaired UTF-16 surrogates across HTTP routes.

``json.loads`` decodes unpaired UTF-16 surrogate escapes (``\\ud800``–``\\udfff``)
and WTF-8 surrogate byte sequences into Python strings that cannot be encoded as
strict UTF-8. Pydantic v2 skips UTF-8 conversion on unconstrained ``str``,
``str | None``, container, and ``dict[str, Any]`` fields, allowing unpaired
surrogates to reach SQLite and downstream codecs unless refused at the HTTP
boundary.

These integration tests verify:
- ``POST /api/v1/auth/login`` (both ``email`` and ``password``), every
  unauthenticated JSON route, and authenticated ``dict[str, Any]`` writes answer
  ``422`` with security headers, a UTF-8 safe ``U+FFFD`` echo, and zero durable
  state mutation;
- valid UTF-16 surrogate pairs (outside the Basic Multilingual Plane) and BMP
  non-ASCII text are accepted and round-trip intact;
- outer middleware and raw-body route precedence holds (``401`` on unauthenticated
  calls to protected routes, ``400`` on forged signed webhooks even when their
  raw JSON carries a lone surrogate, and ``413`` on oversized JSON bodies
  including ``DELETE``);
- ``RAW_BODY_ROUTES`` matches the exact set of HTTP routes in ``src/fluctara``
  whose handlers or dependencies read ``request.body()``, ``request.stream()``,
  or ``request.form()`` directly.
"""

from __future__ import annotations

import ast
import base64
import importlib
import inspect
import json
import re
import sqlite3
from collections.abc import Collection, Iterator, Mapping
from contextlib import closing
from importlib.util import resolve_name
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from httpx2 import Response as ClientResponse
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1 import billing as billing_mod
from fluctara.api.v1.claims import reset_claim_lifecycle_store
from fluctara.api.v1.evidence_graph import reset_evidence_graph_store
from fluctara.api.v1.order_checkout import payment_provider as checkout_provider_dep
from fluctara.api.v1.registry import ROUTERS
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.commerce.provider import PolarSandboxProvider
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.mail.provider import reset_mail_provider
from fluctara.middleware.input_validator import MAX_BODY_BYTES
from fluctara.middleware.validation_errors import (
    MAX_DEPTH_MARKER,
    MAX_ECHO_NODES,
    MAX_NODES_MARKER,
    RAW_BODY_ROUTES,
)
from fluctara.platform.auth import create_token
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import _AUTH_SECRET, create_app
from tests.json_depth_support import DECODED_DEPTHS, REFUSED_DEPTHS, assert_parse_refusal

JSON_HIGH_SURROGATE = chr(92) + "ud800"
JSON_LOW_SURROGATE = chr(92) + "udfff"
JSON_SURROGATE_PAIR = chr(92) + "ud83d" + chr(92) + "ude00"
EMOJI_GRIN = chr(0x1F600)
REPLACEMENT = chr(0xFFFD)
POLAR_WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"boundary-polar-webhook-secret!!").decode()
STRIPE_WEBHOOK_SECRET = "whsec_boundary_stripe_secret_material"


def _mock_polar_transport(request: httpx.Request) -> httpx.Response:
    """Reject unexpected outbound calls during local webhook verification tests."""
    return httpx.Response(404)


@pytest.fixture(scope="module")
def _shared_boundary_app() -> Iterator[tuple[FastAPI, Any]]:
    """Build the FastAPI application once per module with dev rate-limit ceilings."""
    mp = pytest.MonkeyPatch()
    mp.setenv("FLUCTARA_DEV_MODE", "1")

    orm_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    session_factory = sessionmaker(bind=orm_engine, autoflush=False, expire_on_commit=False)

    def _override_db() -> Iterator[Any]:
        with session_factory() as db:
            yield db

    polar_provider = PolarSandboxProvider(
        access_token="sandbox-token",
        webhook_secret=POLAR_WEBHOOK_SECRET,
        success_url="https://fluctara.com/purchase/confirmation?checkout_id={CHECKOUT_ID}",
        return_url="https://fluctara.com/programmes",
        client=httpx.Client(transport=httpx.MockTransport(_mock_polar_transport)),
    )

    app = create_app()
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[checkout_provider_dep] = lambda: polar_provider
    try:
        yield app, orm_engine
    finally:
        app.dependency_overrides.clear()
        orm_engine.dispose()
        mp.undo()


@pytest.fixture
def boundary_env(
    _shared_boundary_app: tuple[FastAPI, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[dict[str, Any]]:
    """Isolate per-test SQLite, ORM, mail, claim, and webhook state around the shared app."""
    app, orm_engine = _shared_boundary_app
    db_file = tmp_path / "fluctara.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(db_file))
    monkeypatch.setenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", str(tmp_path / "claims.db"))
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(tmp_path / "evidence.db"))
    monkeypatch.setenv("FLUCTARA_COMMERCE_OWNER_ID", "merchant-boundary")
    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", "t" * 36)
    monkeypatch.setenv(
        "FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON",
        json.dumps({"sku-focus-chf": "polar-product-focus"}),
    )
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", STRIPE_WEBHOOK_SECRET)

    Base.metadata.drop_all(orm_engine)
    Base.metadata.create_all(orm_engine)
    reset_user_store()
    reset_mail_provider(close_store=True)
    reset_claim_lifecycle_store()
    reset_evidence_graph_store()
    billing_mod._engine = SubscriptionBilling()

    try:
        yield {
            "app": app,
            "auth_db": tmp_path / "auth.db",
        }
    finally:
        billing_mod._engine = None
        reset_user_store()
        reset_mail_provider(close_store=True)
        reset_claim_lifecycle_store()
        reset_evidence_graph_store()


def _assert_422_with_security_headers(response: ClientResponse, expected_loc: list[Any]) -> None:
    """Assert a UTF-8 serialisable 422 response carrying outer security headers."""
    assert response.status_code == 422, response.text
    decoded = response.content.decode("utf-8")
    assert "Traceback" not in decoded
    assert "UnicodeEncodeError" not in decoded
    assert "codec" not in decoded
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"
    assert "max-age=" in response.headers.get("strict-transport-security", "")
    detail = response.json()["detail"]
    assert isinstance(detail, list) and detail
    assert detail[0]["type"] == "string_unicode"
    assert detail[0]["loc"] == expected_loc
    assert REPLACEMENT in json.dumps(detail[0], ensure_ascii=False)


def _login_attempt_count(auth_db: Path) -> int:
    """Count rows in ``login_attempts`` when the auth SQLite file exists."""
    if not auth_db.exists():
        return 0
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='login_attempts'"
        ).fetchone()
        if row is None:
            return 0
        count_row = conn.execute("SELECT COUNT(*) FROM login_attempts").fetchone()
        return int(count_row[0]) if count_row is not None else 0


def test_login_lone_surrogates_refused_with_422_headers_and_zero_attempts(
    boundary_env: dict[str, Any],
) -> None:
    """Login refuses lone surrogates in email and password without touching SQLite."""
    app = boundary_env["app"]
    auth_db: Path = boundary_env["auth_db"]
    client = TestClient(app, raise_server_exceptions=False)

    bad_email = (
        '{"email": "user' + JSON_HIGH_SURROGATE + '@example.com", "password": "ValidPassword!99"}'
    )
    res_email = client.post(
        "/api/v1/auth/login",
        content=bad_email.encode("ascii"),
        headers={"Content-Type": "application/json"},
    )
    _assert_422_with_security_headers(res_email, ["body", "email"])
    assert res_email.json()["detail"][0]["input"] == f"user{REPLACEMENT}@example.com"
    assert _login_attempt_count(auth_db) == 0

    bad_password = (
        '{"email": "member@example.com", "password": "secret' + JSON_LOW_SURROGATE + '99"}'
    )
    res_password = client.post(
        "/api/v1/auth/login",
        content=bad_password.encode("ascii"),
        headers={"Content-Type": "application/json"},
    )
    _assert_422_with_security_headers(res_password, ["body", "password"])
    assert res_password.json()["detail"][0]["input"] == f"secret{REPLACEMENT}99"
    assert _login_attempt_count(auth_db) == 0

    # A verified account still logs in cleanly immediately afterwards.
    store = get_user_store()
    created = store.create_user(
        email="member@example.com",
        display_name=f"Caf\u00e9 {EMOJI_GRIN}",
        password="UniquePassphrase!2026#Boundary",
    )
    store.mark_email_verified(created.id)
    valid_login = client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "UniquePassphrase!2026#Boundary"},
    )
    assert valid_login.status_code == 200, valid_login.text
    assert valid_login.json()["user"]["display_name"] == f"Caf\u00e9 {EMOJI_GRIN}"


@pytest.mark.parametrize(
    ("path", "raw_json", "expected_loc"),
    [
        (
            "/api/v1/auth/register",
            '{"email": "new'
            + JSON_HIGH_SURROGATE
            + '@example.com", "password": "UniquePassphrase!2026#Reg", "display_name": "Ada"}',
            ["body", "email"],
        ),
        (
            "/api/v1/auth/password-reset/request",
            '{"email": "reset' + JSON_HIGH_SURROGATE + '@example.com"}',
            ["body", "email"],
        ),
        (
            "/api/v1/auth/password-reset/confirm",
            '{"email": "reset@example.com", "token": "'
            + ("a" * 16)
            + JSON_LOW_SURROGATE
            + '", "password": "UniquePassphrase!2026#Conf"}',
            ["body", "token"],
        ),
        (
            "/api/v1/auth/email/verify",
            '{"email": "verify'
            + JSON_HIGH_SURROGATE
            + '@example.com", "token": "'
            + ("a" * 20)
            + '"}',
            ["body", "email"],
        ),
        (
            "/api/v1/auth/email/resend-verification",
            '{"email": "resend' + JSON_HIGH_SURROGATE + '@example.com"}',
            ["body", "email"],
        ),
        (
            "/api/v1/auth/passkeys/authentication/options",
            '{"email": "passkey' + JSON_HIGH_SURROGATE + '@example.com"}',
            ["body", "email"],
        ),
        (
            "/api/v1/auth/passkeys/authentication/verify",
            '{"ceremony_token": "'
            + ("a" * 20)
            + '", "credential": {"id": "cred'
            + JSON_HIGH_SURROGATE
            + '"}}',
            ["body", "credential", "id"],
        ),
        (
            "/api/v1/public-purchases",
            '{"idempotency_key": "aaaa-aaaa-0001", "sku_id": "sku-focus-chf", '
            '"email": "buyer' + JSON_HIGH_SURROGATE + '@example.com", '
            '"locale": "en", "terms_version": "2026-01", '
            '"media_licence_version": "2026-01", '
            '"statutory_rights_notice_version": "2026-01", '
            '"immediate_digital_delivery_requested": true, '
            '"statutory_rights_notice_acknowledged": true}',
            ["body", "email"],
        ),
        (
            "/api/v1/public-purchases/recovery",
            '{"email": "buyer' + JSON_LOW_SURROGATE + '@example.com"}',
            ["body", "email"],
        ),
        (
            "/api/v1/public-purchases/access",
            '{"token": "' + ("a" * 32) + JSON_HIGH_SURROGATE + '"}',
            ["body", "token"],
        ),
        (
            "/api/v1/entrainment/classify",
            '{"hz": "ten' + JSON_HIGH_SURROGATE + '"}',
            ["body", "hz"],
        ),
        (
            "/api/v1/mail/unsubscribe/confirm",
            '{"token": "' + ("a" * 32) + JSON_LOW_SURROGATE + '"}',
            ["body", "token"],
        ),
    ],
)
def test_unauthenticated_json_routes_refuse_lone_surrogates_without_500(
    boundary_env: dict[str, Any],
    path: str,
    raw_json: str,
    expected_loc: list[Any],
) -> None:
    """Every public JSON endpoint refuses lone surrogates with 422 and headers."""
    client = TestClient(boundary_env["app"], raise_server_exceptions=False)
    response = client.post(
        path,
        content=raw_json.encode("ascii"),
        headers={"Content-Type": "application/json"},
    )
    _assert_422_with_security_headers(response, expected_loc)


def test_valid_surrogate_pairs_and_bmp_text_accepted_while_lone_dict_entries_refused(
    boundary_env: dict[str, Any],
) -> None:
    """Valid UTF-16 surrogate pairs and BMP text pass; lone surrogates in dicts fail."""
    app = boundary_env["app"]
    client = TestClient(app, raise_server_exceptions=False)

    register_body = (
        '{"email": "unicode@example.com", '
        '"password": "UniquePassphrase!2026#Pair", '
        '"display_name": "Miroslav Caf\\u00e9 ' + JSON_SURROGATE_PAIR + '"}'
    )
    reg = client.post(
        "/api/v1/auth/register",
        content=register_body.encode("ascii"),
        headers={"Content-Type": "application/json"},
    )
    assert reg.status_code == 201, reg.text
    user_id = reg.json()["user"]["id"]
    assert reg.json()["user"]["display_name"] == f"Miroslav Caf\u00e9 {EMOJI_GRIN}"

    auth_headers = {
        "Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}",
        "Content-Type": "application/json",
    }
    valid_prefs_body = (
        '{"preferences": {"label_'
        + JSON_SURROGATE_PAIR
        + '": "notes caf\\u00e9 '
        + JSON_SURROGATE_PAIR
        + '", "nested": ["ok", 7]}}'
    )
    ok_prefs = client.patch(
        "/api/v1/auth/preferences",
        content=valid_prefs_body.encode("ascii"),
        headers=auth_headers,
    )
    assert ok_prefs.status_code == 200, ok_prefs.text
    expected_prefs = {
        f"label_{EMOJI_GRIN}": f"notes caf\u00e9 {EMOJI_GRIN}",
        "nested": ["ok", 7],
    }
    assert ok_prefs.json()["preferences"] == expected_prefs

    bad_value_body = '{"preferences": {"nested": {"note": "bad' + JSON_HIGH_SURROGATE + '"}}}'
    refused_value = client.patch(
        "/api/v1/auth/preferences",
        content=bad_value_body.encode("ascii"),
        headers=auth_headers,
    )
    _assert_422_with_security_headers(refused_value, ["body", "preferences", "nested", "note"])

    bad_key_body = '{"preferences": {"key' + JSON_LOW_SURROGATE + '": "value"}}'
    refused_key = client.patch(
        "/api/v1/auth/preferences",
        content=bad_key_body.encode("ascii"),
        headers=auth_headers,
    )
    _assert_422_with_security_headers(refused_key, ["body", "preferences", f"key{REPLACEMENT}"])

    stored_user = get_user_store().get_user(user_id)
    assert stored_user is not None
    assert stored_user.preferences == expected_prefs


def test_precedence_auth_401_forged_webhooks_400_and_oversized_413(
    boundary_env: dict[str, Any],
) -> None:
    """Auth (401), webhook HMACs (400), and body ceilings (413) precede 422."""
    client = TestClient(boundary_env["app"], raise_server_exceptions=False)

    # 1. Protected route without credentials answers 401 before inspecting JSON.
    unauth = client.post(
        "/api/v1/claims",
        content=('{"statement": "unauth' + JSON_HIGH_SURROGATE + '"}').encode("ascii"),
        headers={"Content-Type": "application/json"},
    )
    assert unauth.status_code == 401, unauth.text
    assert unauth.json() == {"detail": "Not authenticated"}

    # 2. Signed billing webhook receives exact raw bytes and refuses bad signature with 400.
    forged_billing = client.post(
        "/api/v1/billing/webhook",
        content=('{"type": "evt' + JSON_HIGH_SURROGATE + '"}').encode("ascii"),
        headers={
            "Content-Type": "application/json",
            "Stripe-Signature": "t=1700000000,v1=deadbeef",
        },
    )
    assert forged_billing.status_code == 400, forged_billing.text
    assert forged_billing.json() == {"detail": "Invalid webhook signature"}

    # 3. Signed Polar commerce webhook receives exact raw bytes and refuses with 400.
    forged_polar = client.post(
        "/api/v1/order-checkout/webhooks/polar",
        content=('{"type": "order.paid", "note": "x' + JSON_LOW_SURROGATE + '"}').encode("ascii"),
        headers={
            "Content-Type": "application/json",
            "webhook-id": "msg_forged",
            "webhook-timestamp": "1700000000",
            "webhook-signature": "v1,Zm9yZ2Vk",
        },
    )
    assert forged_polar.status_code == 400, forged_polar.text
    assert forged_polar.json() == {"detail": "Invalid provider webhook"}

    # 4. Oversized POST and oversized DELETE (exempt in InputValidatorMiddleware) answer 413.
    oversized = b'{"pad": "' + (b"x" * MAX_BODY_BYTES) + b'\\ud800"}'
    over_post = client.post(
        "/api/v1/auth/login",
        content=oversized,
        headers={"Content-Type": "application/json"},
    )
    assert over_post.status_code == 413, over_post.text
    assert over_post.json() == {"detail": "Request body too large"}

    over_delete = client.request(
        "DELETE",
        "/api/v1/claims/nonexistent",
        content=oversized,
        headers={
            "Authorization": f"Bearer {create_token('member-1', _AUTH_SECRET)}",
            "Content-Type": "application/json",
        },
    )
    assert over_delete.status_code == 413, over_delete.text
    assert over_delete.json() == {"detail": "Request body too large"}


_BODY_CALL = re.compile(r"\.(?:body|stream|form)\(")


def _module_raw_body_functions(tree: ast.Module, readers: Collection[str] = ()) -> set[str]:
    """Return function names in ``tree`` that call ``.body()``, ``.stream()`` or ``.form()``.

    ``readers`` are the names that ``tree`` imports from a module whose function of that
    name reads the body, so a call to one of them counts as well.

    A stream opened on a parameter annotated ``httpx.Client`` is an outbound request to a
    provider and reads no request body of ours.
    """
    direct: set[str] = set()
    call_graph: dict[str, set[str]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            callees: set[str] = set()
            outbound = {
                f"{arg.arg}.stream"
                for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
                if arg.annotation is not None and ast.unparse(arg.annotation) == "httpx.Client"
            }
            for child in ast.walk(node):
                if isinstance(child, ast.Call) and ast.unparse(child.func) not in outbound:
                    if isinstance(child.func, ast.Attribute) and child.func.attr in {
                        "body",
                        "stream",
                        "form",
                    }:
                        direct.add(node.name)
                    elif isinstance(child.func, ast.Name):
                        callees.add(child.func.id)
            call_graph[node.name] = callees
            if callees & set(readers):
                direct.add(node.name)
    changed = True
    while changed:
        changed = False
        for fn_name, callees in call_graph.items():
            if fn_name not in direct and (callees & direct):
                direct.add(fn_name)
                changed = True
    return direct


def _imported_readers(
    tree: ast.Module, package: str, readers: Mapping[str, set[str]]
) -> dict[str, str]:
    """Map each name that ``tree`` imports and that reads a body to the module it comes from.

    ``package`` is the package of ``tree``, from which its relative imports start.
    """
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                if alias.name in readers.get(module, set()):
                    found[alias.asname or alias.name] = module
    return found


def _route_callables(route: APIRoute) -> Iterator[Any]:
    """Yield the endpoint and every transitive ``Depends`` callable of ``route``."""
    yield route.endpoint
    stack = list(route.dependant.dependencies)
    seen: set[Any] = set()
    while stack:
        dep = stack.pop()
        if dep.call is not None and dep.call not in seen:
            seen.add(dep.call)
            yield dep.call
        stack.extend(dep.dependencies)


def test_raw_body_routes_match_every_route_reading_request_bytes_directly() -> None:
    """``RAW_BODY_ROUTES`` equals the exact set of raw-body HTTP routes in ``src/fluctara``."""
    from fluctara.middleware import validation_errors

    assert validation_errors.__file__ is not None
    package_root = Path(validation_errors.__file__).resolve().parents[1]
    middleware_dir = package_root / "middleware"
    sources: dict[str, str] = {}
    packages: dict[str, str] = {}

    for py_file in sorted(package_root.rglob("*.py")):
        if py_file.is_relative_to(middleware_dir):
            continue
        rel = py_file.relative_to(package_root.parent).with_suffix("")
        name = ".".join(rel.parts).removesuffix(".__init__")
        sources[name] = py_file.read_text(encoding="utf-8")
        packages[name] = ".".join(rel.parts[:-1])

    own_readers = {
        name: found
        for name, text in sources.items()
        if _BODY_CALL.search(text) and (found := _module_raw_body_functions(ast.parse(text)))
    }
    raw_functions_by_module = dict(own_readers)
    # A reader shared by several route modules makes every function that calls it a reader too.
    shared_by: dict[str, set[str]] = {}
    passed_on: set[str] = set()
    for name, text in sources.items():
        if not any(source.rpartition(".")[2] in text for source in own_readers):
            continue
        tree = ast.parse(text)
        imported = _imported_readers(tree, packages[name], own_readers)
        if not imported:
            continue
        if found := _module_raw_body_functions(tree, imported):
            raw_functions_by_module[name] = found
            for source in imported.values():
                shared_by.setdefault(source, set()).add(name)
        else:
            passed_on.update(imported.values())

    router_modules = {lazy._module for lazy in ROUTERS}
    # A shared reader that a module imports without calling it, as a dependency would, can
    # belong to any route: then load every router. Otherwise load only the modules that read.
    shared_raw_modules = (
        set(raw_functions_by_module) - router_modules - set(shared_by)
    ) | passed_on
    discovered: set[tuple[str, str]] = set()
    matched_functions: set[tuple[str, str]] = set()

    for lazy in ROUTERS:
        if lazy._module not in raw_functions_by_module and not shared_raw_modules:
            continue
        mod = importlib.import_module(lazy._module)
        router = getattr(mod, lazy._attr)
        for route in router.routes:
            if not isinstance(route, APIRoute):
                continue
            for fn in _route_callables(route):
                unwrapped = inspect.unwrap(fn)
                fn_mod = getattr(unwrapped, "__module__", "")
                fn_name = getattr(unwrapped, "__name__", "")
                if fn_name in raw_functions_by_module.get(fn_mod, set()):
                    matched_functions.add((fn_mod, fn_name))
                    for method in sorted(route.methods or ()):
                        discovered.add((method, route.path))

    # Every module containing a raw-body reader must map to at least one discovered route,
    # its own or one of a module that calls the reader.
    matched_modules = {mod_name for mod_name, _ in matched_functions}
    matched_modules |= {source for source, users in shared_by.items() if users & matched_modules}
    assert matched_modules == set(raw_functions_by_module)
    assert discovered == RAW_BODY_ROUTES


def _deep_json_object(depth: int) -> str:
    """Build a JSON object nested ``depth`` levels deep with a scalar leaf."""
    return '{"a":' * depth + "1" + "}" * depth


def _deep_json_list(depth: int) -> str:
    """Build a JSON array nested ``depth`` levels deep with a scalar leaf."""
    return "[" * depth + "1" + "]" * depth


def _assert_bounded_422(response: ClientResponse, expected_marker: str) -> None:
    """Assert a UTF-8 422 response whose detail carries ``expected_marker`` and security headers."""
    assert response.status_code == 422, response.text
    decoded = response.content.decode("utf-8")
    assert "Traceback" not in decoded
    assert "RecursionError" not in decoded
    assert response.headers.get("x-content-type-options") == "nosniff"
    detail = response.json()["detail"]
    assert isinstance(detail, list) and detail
    assert expected_marker in json.dumps(detail, ensure_ascii=False)


@pytest.mark.parametrize("depth", DECODED_DEPTHS)
def test_deep_nested_and_wide_and_binary_422_across_route_body_shapes(
    boundary_env: dict[str, Any],
    depth: int,
) -> None:
    """Return bounded 422 (never 500) on deep payloads across every route body shape.

    Depth 100 is decoded on every supported interpreter and 5000 from CPython 3.12
    (``tests.json_depth_support``); deeper bodies are the parse-refusal test's.
    """
    client = TestClient(boundary_env["app"], raise_server_exceptions=False)
    token = create_token("depth-probe-user", _AUTH_SECRET)
    auth_json = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    deep_obj = _deep_json_object(depth)
    deep_arr = _deep_json_list(depth)

    # 1. Scalar-field BaseModel body (exact community profile route): deep object on str field,
    # missing required field echoing whole body with a deep extra sibling, wide list, and raw bytes.
    scalar_field = client.post(
        "/api/v1/community/profiles",
        content=('{"display_name":' + deep_obj + "}").encode("ascii"),
        headers=auth_json,
    )
    _assert_bounded_422(scalar_field, MAX_DEPTH_MARKER)
    assert scalar_field.json()["detail"][0]["loc"] == ["body", "display_name"]

    missing_with_deep_sibling = client.post(
        "/api/v1/community/profiles",
        content=('{"bio":"ok","extra":' + deep_obj + "}").encode("ascii"),
        headers=auth_json,
    )
    _assert_bounded_422(missing_with_deep_sibling, MAX_DEPTH_MARKER)
    assert missing_with_deep_sibling.json()["detail"][0]["input"]["bio"] == "ok"

    wide_missing = client.post(
        "/api/v1/community/profiles",
        content=json.dumps({"extra": list(range(MAX_ECHO_NODES + 100))}).encode("ascii"),
        headers=auth_json,
    )
    _assert_bounded_422(wide_missing, MAX_NODES_MARKER)

    non_utf8_body = client.post(
        "/api/v1/community/profiles",
        content=b"\xff\xfe",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "text/plain"},
    )
    _assert_bounded_422(non_utf8_body, REPLACEMENT)

    # 2. Top-level JSON list body (clinicalcompat score route).
    list_body = client.post(
        "/api/v3/clinical/instruments/phq9/score",
        content=deep_arr.encode("ascii"),
        headers=auth_json,
    )
    _assert_bounded_422(list_body, MAX_DEPTH_MARKER)

    # 3. Top-level JSON dict[str, Any] body (localizationcompat profile update route).
    dict_body = client.put(
        "/api/v3/localization/accessibility/profile/me",
        content=deep_arr.encode("ascii"),
        headers=auth_json,
    )
    _assert_bounded_422(dict_body, MAX_DEPTH_MARKER)

    # 4. Multi-Body(...) embedded parameters (gamma safety-check route).
    multi_body = client.post(
        "/api/v2/gamma/safety-check",
        content=('{"preset_id":' + deep_obj + ',"user_conditions":' + deep_arr + "}").encode(
            "ascii"
        ),
        headers=auth_json,
    )
    _assert_bounded_422(multi_body, MAX_DEPTH_MARKER)

    # 5. Nested BaseModel body (clinicalvalidation create study with ArmRequest list)
    # plus dict[str, Any] field alongside a failing Literal field (profiles export).
    nested_model = client.post(
        "/api/v1/clinicalvalidation/studies/create",
        content=(
            '{"title":"Study","arms":[{"name":' + deep_obj + '}],"primary_endpoints":["phq9"]}'
        ).encode("ascii"),
        headers=auth_json,
    )
    _assert_bounded_422(nested_model, MAX_DEPTH_MARKER)
    assert nested_model.json()["detail"][0]["loc"] == ["body", "arms", 0, "name"]

    dict_field_with_invalid_enum = client.post(
        "/api/v1/profiles/export",
        content=('{"profile_data":' + deep_obj + ',"format":"bogus"}').encode("ascii"),
        headers=auth_json,
    )
    assert dict_field_with_invalid_enum.status_code == 422, dict_field_with_invalid_enum.text
    assert dict_field_with_invalid_enum.json()["detail"][0]["loc"] == ["body", "format"]

    # 6. Deep lone-surrogate payload handled by JsonUnicodeBoundaryMiddleware + 422 handler.
    deep_surrogate = (
        '{"display_name":' + '{"a":' * depth + '"' + JSON_HIGH_SURROGATE + '"' + "}" * depth + "}"
    ).encode("ascii")
    surrogate_res = client.post(
        "/api/v1/community/profiles",
        content=deep_surrogate,
        headers=auth_json,
    )
    _assert_bounded_422(surrogate_res, REPLACEMENT)
    assert surrogate_res.json()["detail"][0]["type"] == "string_unicode"
    assert len(surrogate_res.json()["detail"][0]["loc"]) == depth + 2


@pytest.mark.parametrize("depth", REFUSED_DEPTHS)
def test_a_body_beyond_the_decoder_is_a_fixed_400_across_route_body_shapes(
    boundary_env: dict[str, Any],
    depth: int,
) -> None:
    """A body deeper than this interpreter's decoder takes is a fixed 400 on every body shape.

    FastAPI's body parser refuses it before validation, with or without a lone surrogate,
    and the response is never a 500.
    """
    client = TestClient(boundary_env["app"], raise_server_exceptions=False)
    token = create_token("depth-probe-user", _AUTH_SECRET)
    auth_json = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    deep_obj = _deep_json_object(depth)
    deep_arr = _deep_json_list(depth)
    deep_surrogate = '{"a":' * depth + '"' + JSON_HIGH_SURROGATE + '"' + "}" * depth
    for method, path, body in (
        ("POST", "/api/v1/community/profiles", '{"display_name":' + deep_obj + "}"),
        ("POST", "/api/v3/clinical/instruments/phq9/score", deep_arr),
        ("PUT", "/api/v3/localization/accessibility/profile/me", deep_arr),
        (
            "POST",
            "/api/v2/gamma/safety-check",
            '{"preset_id":' + deep_obj + ',"user_conditions":' + deep_arr + "}",
        ),
        (
            "POST",
            "/api/v1/clinicalvalidation/studies/create",
            '{"title":"Study","arms":[{"name":' + deep_obj + '}],"primary_endpoints":["phq9"]}',
        ),
        ("POST", "/api/v1/profiles/export", '{"profile_data":' + deep_obj + ',"format":"bogus"}'),
        ("POST", "/api/v1/community/profiles", '{"display_name":' + deep_surrogate + "}"),
    ):
        response = client.request(method, path, content=body.encode("ascii"), headers=auth_json)
        assert_parse_refusal(response)
        assert response.headers.get("x-content-type-options") == "nosniff"
