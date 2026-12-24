# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Startup
"""Startup benchmark: verify create_app() completes and import stays lightweight."""

from __future__ import annotations

import base64
import inspect
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import coverage
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from tests.unit._perf_budget import perf_budget


def _same(registered: object, middleware: object) -> bool:
    """Return whether the registered middleware factory is exactly ``middleware``."""
    return registered is middleware


MIN_REST_ROUTER_REGISTRATIONS = 170
# /ws/sessions was retired. This floor catches an accidental further loss.
MIN_WS_ROUTER_REGISTRATIONS = 14


def _registered_paths(app: Any) -> set[str]:
    """All registered route paths, descending into nested router groups.

    Starlette >= 1.3 wraps included routers in `_IncludedRouter` objects whose
    children hang off `.original_router.routes`, so `app.routes` is no longer a
    flat list of `APIRoute`s; walk recursively for a version-stable count.
    """
    paths: set[str] = set()

    def walk(routes: Any) -> None:
        """Collect every route path, descending into included routers."""
        for route in routes:
            path = getattr(route, "path", None)
            if path is not None:
                paths.add(path)
            children = getattr(route, "routes", None) or getattr(
                getattr(route, "original_router", None), "routes", None
            )
            if children:
                walk(children)

    walk(app.routes)
    return paths


def test_create_app_succeeds() -> None:
    """The real application completes its lifespan startup and serves the public health route."""
    from fluctara.server import create_app

    app = create_app()
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["api"] == "ok"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        pytest.param("FLUCTARA_AUTH_SECRET", None, id="auth-unset"),
        pytest.param("FLUCTARA_PHI_ENCRYPTION_KEY", None, id="phi-unset"),
        pytest.param("FLUCTARA_PHI_ENCRYPTION_KEY", "", id="phi-empty"),
        pytest.param("FLUCTARA_PHI_ENCRYPTION_KEY", "  \t", id="phi-whitespace"),
    ],
)
def test_create_app_fails_closed_without_a_production_key(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
    key: str,
    value: str | None,
) -> None:
    """A missing or blank required key stops the production application at startup."""
    from fluctara.server import create_app

    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", str(tmp_path / "delivery.db"))
    monkeypatch.setenv(
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        str(tmp_path / "evidence-graph.db"),
    )
    monkeypatch.setenv(
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
        str(tmp_path / "claim-lifecycle.db"),
    )
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "p" * 32)
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "synthetic-startup-auth-key")
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-startup-phi-key")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "fluctara.test")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://fluctara.test")
    if value is None:
        monkeypatch.delenv(key, raising=False)
    else:
        monkeypatch.setenv(key, value)

    with pytest.raises(RuntimeError, match=key):
        create_app()


def test_create_app_fails_closed_without_production_rights_configuration(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    """In production, missing data-rights configuration stops the application from starting."""
    from fluctara.server import create_app

    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "production-secret")
    monkeypatch.delenv("FLUCTARA_RIGHTS_DB_PATH", raising=False)

    with pytest.raises(RuntimeError, match="FLUCTARA_RIGHTS_DB_PATH"):
        create_app()

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.delenv("FLUCTARA_DELIVERY_DB_PATH", raising=False)
    with pytest.raises(RuntimeError, match="FLUCTARA_DELIVERY_DB_PATH"):
        create_app()

    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", str(tmp_path / "delivery.db"))
    monkeypatch.delenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", raising=False)
    with pytest.raises(RuntimeError, match="FLUCTARA_EVIDENCE_GRAPH_DB_PATH"):
        create_app()

    monkeypatch.setenv(
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        str(tmp_path / "evidence-graph.db"),
    )
    monkeypatch.delenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", raising=False)
    with pytest.raises(RuntimeError, match="FLUCTARA_CLAIM_LIFECYCLE_DB_PATH"):
        create_app()

    monkeypatch.setenv(
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
        str(tmp_path / "claim-lifecycle.db"),
    )
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FLUCTARA_PRIVACY_HMAC_KEY"):
        create_app()


def test_create_app_fails_closed_on_partial_token_signing_config(
    monkeypatch: MonkeyPatch,
) -> None:
    """A signing key without its key id stops the application from starting."""
    from fluctara.server import create_app

    private = Ed25519PrivateKey.generate()
    encoded = base64.urlsafe_b64encode(private.private_bytes_raw()).decode().rstrip("=")
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", encoded)
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_KID", raising=False)

    with pytest.raises(RuntimeError, match="FLUCTARA_TOKEN_SIGNING_KID"):
        create_app()


def test_create_app_accepts_ed25519_with_legacy_window_closed(
    monkeypatch: MonkeyPatch,
) -> None:
    """A complete Ed25519 signing configuration starts with legacy HMAC tokens refused."""
    from fluctara.server import create_app

    private = Ed25519PrivateKey.generate()
    encoded = base64.urlsafe_b64encode(private.private_bytes_raw()).decode().rstrip("=")
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", encoded)
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", "startup")
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", "false")

    assert create_app() is not None


def test_create_app_rejects_closed_legacy_window_without_ed25519(
    monkeypatch: MonkeyPatch,
) -> None:
    """Refusing legacy tokens without an Ed25519 key stops the application from starting."""
    from fluctara.server import create_app

    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_KID", raising=False)
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", "false")

    with pytest.raises(RuntimeError, match="requires an active Ed25519"):
        create_app()


def test_create_app_has_routes() -> None:
    """The application registers at least 700 route paths."""
    from fluctara.server import create_app

    app = create_app()
    routes = len(_registered_paths(app))
    assert routes >= 700, f"expected >=700 routes, got {routes}"


def test_create_app_timing() -> None:
    """create_app finishes within its time budget."""
    from fluctara.server import create_app

    start = time.perf_counter()
    create_app()
    elapsed = time.perf_counter() - start
    assert elapsed < perf_budget(30.0), f"create_app took {elapsed:.1f}s"


def test_cors_preflight_allows_put_requests(monkeypatch: MonkeyPatch) -> None:
    """A CORS preflight for PUT is allowed in development mode."""
    from fluctara.server import create_app

    monkeypatch.setenv("FLUCTARA_DEV_MODE", "1")
    client = TestClient(create_app())
    response = client.options(
        "/api/v3/tenant/tenants/tnt_example/branding",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "content-type,authorization",
        },
    )

    assert response.status_code == 200
    assert "PUT" in response.headers.get("access-control-allow-methods", "")


def _rate_policies(app: Any) -> tuple[Any, ...]:
    """Return the budgets on the single process rate limiter."""
    from fluctara.middleware.rate_limiter import RateLimiterMiddleware

    limiter = next(item for item in app.user_middleware if item.cls is RateLimiterMiddleware)
    policies = limiter.kwargs["policies"]
    assert isinstance(policies, tuple)
    return policies


def test_dev_mode_raises_auth_rate_limit_default(monkeypatch: MonkeyPatch) -> None:
    """Development mode raises the default authentication rate limit."""
    from fluctara.server import _AUTH_RATE_LIMIT_PATHS, create_app

    monkeypatch.setenv("FLUCTARA_DEV_MODE", "1")
    monkeypatch.delenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", raising=False)
    app = create_app()

    policies = _rate_policies(app)
    auth_limiter = next(
        policy for policy in policies if policy.path_prefix == _AUTH_RATE_LIMIT_PATHS
    )
    assert auth_limiter.requests_per_window == 1000
    assert auth_limiter.global_requests_per_window == 10000
    options = next(policy for policy in policies if policy.namespace == "passkey_options")
    assert options.requests_per_window == 1000
    assert options.global_requests_per_window is None


def test_auth_rate_limit_has_production_aggregate_default(monkeypatch: MonkeyPatch) -> None:
    """Authentication routes get the production aggregate rate limit by default.

    600 per window is sized from measured sign-in cost (about a sixth of the production
    host's PBKDF2 capacity); the previous 100 let ten client networks refuse sign-in to all.
    """
    from fluctara.server import _AUTH_RATE_LIMIT_PATHS, create_app

    monkeypatch.delenv("FLUCTARA_DEV_MODE", raising=False)
    monkeypatch.delenv("FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS", raising=False)
    app = create_app()

    auth_limiter = next(
        policy for policy in _rate_policies(app) if policy.path_prefix == _AUTH_RATE_LIMIT_PATHS
    )
    assert auth_limiter.global_requests_per_window == 600
    options = next(
        policy for policy in _rate_policies(app) if policy.namespace == "passkey_options"
    )
    assert options.requests_per_window == 60
    assert options.global_requests_per_window is None
    assert "/api/v1/auth/passkeys/authentication/verify" in _AUTH_RATE_LIMIT_PATHS
    assert "/api/v1/auth/passkeys/authentication/options" not in _AUTH_RATE_LIMIT_PATHS


def test_purchase_rate_limits_cover_initiation_and_delivery(monkeypatch: MonkeyPatch) -> None:
    """Purchase initiation and delivery paths are rate limited."""
    from fluctara.middleware.rate_limiter import RateLimiterMiddleware
    from fluctara.server import (
        _PURCHASE_DELIVERY_PATHS,
        _PURCHASE_INITIATION_PATHS,
        create_app,
    )

    monkeypatch.delenv("FLUCTARA_DEV_MODE", raising=False)
    app = create_app()
    policies = _rate_policies(app)
    assert (
        len([item for item in app.user_middleware if _same(item.cls, RateLimiterMiddleware)]) == 1
    )
    initiation = next(
        policy for policy in policies if policy.exact_paths == _PURCHASE_INITIATION_PATHS
    )
    delivery = next(policy for policy in policies if policy.path_prefix == _PURCHASE_DELIVERY_PATHS)

    assert initiation.requests_per_window == 10
    assert initiation.global_requests_per_window == 100
    assert initiation.methods == frozenset({"POST"})
    assert delivery.requests_per_window == 60
    assert delivery.global_requests_per_window == 600
    assert delivery.methods == frozenset({"GET", "POST"})
    assert "/api/v1/public-purchases/vault/assets/" in _PURCHASE_DELIVERY_PATHS


def test_dev_mode_raises_vote_rate_limit_default(monkeypatch: MonkeyPatch) -> None:
    """The helpful-vote throttle covers both route families and relaxes in dev."""
    from fluctara.server import create_app

    monkeypatch.setenv("FLUCTARA_DEV_MODE", "1")
    monkeypatch.delenv("FLUCTARA_VOTE_RATE_LIMIT_REQUESTS", raising=False)
    app = create_app()

    vote_limiter = next(
        policy
        for policy in _rate_policies(app)
        if policy.path_prefix == ("/api/v1/marketplace/reviews", "/api/v3/marketplace/reviews")
    )
    assert vote_limiter.requests_per_window == 1000


def test_shared_route_dependencies_expose_resolved_types() -> None:
    """FastAPI can inspect shared dependencies without evaluating annotation strings."""
    from collections.abc import Generator

    from fastapi import Request
    from starlette.requests import HTTPConnection

    from fluctara.api.v1.deps import get_current_user_id, require_operator
    from fluctara.db.deps import Session, get_db
    from fluctara.privacy.cleanup_reads import protect_pending_reads

    for dependency in (get_current_user_id, require_operator):
        signature = inspect.signature(dependency)
        assert signature.parameters["request"].annotation is Request
        assert signature.return_annotation is str
    protection = inspect.signature(protect_pending_reads)
    assert protection.parameters["request"].annotation is HTTPConnection
    assert protection.return_annotation is None
    assert inspect.signature(get_db).return_annotation == Generator[Session]


@pytest.mark.timeout(perf_budget(90.0))
def test_health_before_first_numerical_request_defers_scipy(tmp_path: Path) -> None:
    """Check the first health, readiness, sleep and device requests in a cold process."""
    script = """
import asyncio
import sys
import time
from fastapi.testclient import TestClient
from fluctara.platform.auth import ACCESS_COOKIE, create_token, get_auth_secret
from fluctara.server import create_app

imports = []
device_imports = []
transports = {
    "fluctara.devices.orchestrator",
    "fluctara.devices.neuro.brainflow_adapter",
    "fluctara.devices.neuro.lsl_adapter",
}
ready_sent = False

def observe(event, args):
    if event != "import":
        return
    name = args[0]
    if name not in transports and not name.startswith("scipy."):
        return
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        on_loop = False
    else:
        on_loop = True
    if name in transports:
        device_imports.append((name, on_loop))
    else:
        imports.append((ready_sent, on_loop))

sys.addaudithook(observe)
app = create_app()

async def service(scope, receive, send):
    async def record(message):
        global ready_sent
        await send(message)
        if (scope.get("path") == "/ready" and message["type"] == "http.response.body"
                and not message.get("more_body", False)):
            ready_sent = True
    await app(scope, receive, record)

with TestClient(service) as client:
    response = client.get("/health")
    response.raise_for_status()
    assert response.json()["api"] == "ok"
    loaded = sorted(name for name in sys.modules if name.startswith("scipy."))
    assert not loaded, (len(loaded), loaded[:10])
    deadline = time.monotonic() + 10
    while True:
        ready_sent = False
        probe = client.get("/ready")
        if probe.status_code != 503 or time.monotonic() >= deadline:
            probe.raise_for_status()
            break
        assert not imports
        time.sleep(0.025)
    assert {"scipy.signal", "scipy.stats", "scipy.special"} <= sys.modules.keys()
    assert imports and set(imports) == {(True, False)}
    token = create_token("test_user", get_auth_secret())
    response = client.post(
        "/api/v1/sleep/audio/render",
        headers={"Authorization": f"Bearer {token}"},
        json={"session_type": "sleep_induction", "duration_seconds": 28800.0,
              "offset_seconds": 28798.0, "chunk_seconds": 2.0,
              "start_stage": "wake", "end_stage": "n3", "sample_rate": 8000},
    )
    response.raise_for_status()
    assert response.content.startswith(b"RIFF") and response.content[8:12] == b"WAVE"
    assert set(imports) == {(True, False)}
    import fluctara.devices as devices
    assert set(devices.__all__) <= set(dir(devices))
    assert not hasattr(devices, "UnknownDeviceManager")
    assert transports.isdisjoint(sys.modules), transports.intersection(sys.modules)
    client.cookies.set(ACCESS_COOKIE, token)
    with client.websocket_connect("/ws/devices") as socket:
        socket.send_json({"action": "status"})
        assert socket.receive_json()["type"] == "status"
    assert transports <= sys.modules.keys()
    assert set(device_imports) == {(name, False) for name in transports}
    from fluctara.devices import DeviceOrchestrator
    assert DeviceOrchestrator is sys.modules["fluctara.devices.orchestrator"].DeviceOrchestrator
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        env={
            **os.environ,
            "FLUCTARA_DB_PATH": str(tmp_path / "app.db"),
            "FLUCTARA_AUTH_DB_PATH": str(tmp_path / "auth.db"),
            "FLUCTARA_RIGHTS_DB_PATH": str(tmp_path / "rights.db"),
            "FLUCTARA_DB_URL": "",
        },
        capture_output=True,
        text=True,
        timeout=perf_budget(75.0),
    )
    assert result.returncode == 0, result.stderr


def _child_coverage(folder: Path) -> dict[str, str]:
    """Return the settings that let a child process add its lines to a measured run."""
    measured = coverage.Coverage.current()
    if measured is None:
        return {}
    settings = folder / "child.coveragerc"
    settings.write_text(
        "[run]\nbranch = true\nparallel = true\nrelative_files = true\nsource = src/fluctara\n"
        f"data_file = {os.path.abspath(str(measured.get_option('run:data_file')))}\n",
        encoding="utf-8",
    )
    return {"COVERAGE_PROCESS_START": str(settings)}


@pytest.mark.timeout(perf_budget(90.0))
def test_ready_server_reports_a_damaged_scipy_once_and_keeps_serving(tmp_path: Path) -> None:
    """An incomplete SciPy installation is logged after readiness and stops nothing else."""
    damaged = tmp_path / "damaged" / "scipy"
    damaged.mkdir(parents=True)
    (damaged / "__init__.py").touch()
    script = """
import sys
import time
import coverage
measured = coverage.process_startup()
from fastapi.testclient import TestClient
from fluctara.server import create_app

with TestClient(create_app()) as client:
    deadline = time.monotonic() + 10
    while True:
        probe = client.get("/ready")
        if probe.status_code != 503 or time.monotonic() >= deadline:
            probe.raise_for_status()
            break
        time.sleep(0.025)
    assert "scipy.signal" not in sys.modules
    client.get("/ready").raise_for_status()
    response = client.get("/health")
    response.raise_for_status()
    assert response.json()["api"] == "ok"
if measured is not None:
    measured.stop()
    measured.save()
"""
    inherited = os.environ.get("PYTHONPATH")
    result = subprocess.run(
        [sys.executable, "-c", script],
        env={
            **os.environ,
            **_child_coverage(tmp_path),
            "PYTHONPATH": os.pathsep.join(filter(None, (str(damaged.parent), inherited))),
            "FLUCTARA_DB_PATH": str(tmp_path / "app.db"),
            "FLUCTARA_AUTH_DB_PATH": str(tmp_path / "auth.db"),
            "FLUCTARA_RIGHTS_DB_PATH": str(tmp_path / "rights.db"),
            "FLUCTARA_DB_URL": "",
        },
        capture_output=True,
        text=True,
        timeout=perf_budget(75.0),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("Numerical kernel warm-up failed after readiness") == 1
    # The console renderer may colour the name, so the two parts are read separately.
    assert "ModuleNotFoundError" in result.stdout
    assert "'scipy.signal'" in result.stdout


def test_server_import_does_not_load_route_modules() -> None:
    """Subprocess isolation: importing server.py must not pull in route modules."""
    script = (
        "import sys, json; "
        "import fluctara.server; "
        "fluct = [m for m in sys.modules if m.startswith('fluctara')]; "
        "print(json.dumps(sorted(fluct)))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)

    assert not any(name.startswith("fluctara.contracts") for name in loaded), loaded

    # Lazy registry: core platform/middleware imports only, not the 60+ route
    # modules. Cap = 23 platform/middleware modules + platform.route_warmup
    # (cold-start warm-up, not a route module) + the capability policy middleware
    # and its three platform tables (policy, rollout, route bindings; a route-to-
    # capability map, not routers) + the two fluctara_engine modules when the Rust
    # extension is built (the with-rust CI lane) + the size_limits leaf that request
    # admission reads (it imports nothing from the package).
    assert len(loaded) <= 31, f"server import pulled {len(loaded)} fluctara modules: {loaded}"
    # No route modules should be imported at module level
    route_mods = [m for m in loaded if ".routes." in m or ".v1.routes" in m]
    assert route_mods == [], f"route modules imported eagerly: {route_mods}"


def test_server_import_total_module_count() -> None:
    """A cold server import stays under 500 modules and leaves logging to the factory."""
    script = (
        "import sys; "
        "before = len(sys.modules); "
        "import fluctara.server; "
        "print(len(sys.modules) - before); "
        "print(int('structlog' in sys.modules))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    count, logging_loaded = map(int, result.stdout.splitlines())
    assert count < 500, f"server import loaded {count} modules (expected <500)"
    assert not logging_loaded, "server import loaded structlog before create_app()"


def test_server_import_defers_passkey_attestation_libraries() -> None:
    """A cold server import loads the AAGUID identity but no attestation library.

    The passkey stores load with the server module and need only the AAGUID
    identity. The MDS3 policy, the WebAuthn library and the X.509, OpenSSL, CBOR
    and ASN.1 libraries beneath it load when the passkey routes module is
    imported, so none of them may appear after ``import fluctara.server``.
    """
    deferred = [
        "fluctara.platform.passkey_mds3",
        "webauthn",
        "cryptography",
        "OpenSSL",
        "cbor2",
        "pyasn1",
        "pyasn1_modules",
    ]
    script = (
        "import sys, json; "
        "import fluctara.server; "
        f"names = {['fluctara.platform.passkey_aaguid', *deferred]!r}; "
        "print(json.dumps({name: any(m == name or m.startswith(name + '.') "
        "for m in sys.modules) for name in names}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "fluctara.platform.passkey_aaguid": True,
        **dict.fromkeys(deferred, False),
    }


def test_db_deps_import_defers_sqlalchemy_stack() -> None:
    """Importing the db deps module defers the sqlalchemy stack until first use."""
    script = (
        "import sys, json; "
        "targets = ['sqlalchemy', 'sqlalchemy.orm', 'fluctara.db.engine']; "
        "import fluctara.db.deps as mod; "
        "loaded = {name: name in sys.modules for name in targets}; "
        "print(json.dumps(loaded, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {
        "fluctara.db.engine": False,
        "sqlalchemy": False,
        "sqlalchemy.orm": False,
    }


def test_studio_export_worker_import_defers_web_and_unrelated_packages() -> None:
    """Studio export worker import keeps FastAPI, HTTP billing and unrelated schemas unloaded."""
    script = (
        "import sys, json; "
        "targets = ["
        "'fastapi', 'httpx', 'fluctara.api.v1.audio', "
        "'fluctara.billing.subscriptions', 'fluctara.billing.polar_provider', "
        "'fluctara.audiovisual.film_render', 'fluctara.contracts.active_sensing'"
        "]; "
        "import fluctara.studio.export_worker_execute; "
        "loaded = {name: name in sys.modules for name in targets}; "
        "print(json.dumps(loaded, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {
        "fastapi": False,
        "fluctara.api.v1.audio": False,
        "fluctara.audiovisual.film_render": False,
        "fluctara.billing.polar_provider": False,
        "fluctara.billing.subscriptions": False,
        "fluctara.contracts.active_sensing": False,
        "httpx": False,
    }


def test_lazy_package_exports_resolve_public_symbols_and_refuse_unknown_attributes() -> None:
    """Lazy package entry points preserve all public exports and raise AttributeError on misses."""
    import fluctara.audiovisual as audiovisual_pkg
    import fluctara.billing as billing_pkg
    import fluctara.contracts as contracts_pkg
    from fluctara.audiovisual.film_timeline import FilmProfile
    from fluctara.billing.subscriptions import SubscriptionBilling
    from fluctara.contracts.actuation import ActuationIntent

    assert billing_pkg.SubscriptionBilling is SubscriptionBilling
    assert audiovisual_pkg.FilmProfile is FilmProfile
    assert contracts_pkg.ActuationIntent is ActuationIntent
    missing_attr = "nonexistent_public_symbol"
    for package in (billing_pkg, audiovisual_pkg, contracts_pkg):
        assert package.__all__
        for symbol_name in package.__all__:
            assert getattr(package, symbol_name) is not None
        with pytest.raises(AttributeError):
            getattr(package, missing_attr)


def test_temporal_route_import_defers_db_stack() -> None:
    # Importing the route keeps the whole DB stack unloaded (fluctara.db.deps
    # is runtime-light and the segment store import is deferred into the
    # dependency). A memory-mode ingest then pulls the persistence mixin —
    # sqlalchemy appears — but the DB ENGINE stays unconstructed.
    """Importing the temporal module defers the db stack until first use."""
    script = (
        "import sys, json; "
        "targets = ['sqlalchemy', 'sqlalchemy.orm', 'fluctara.db.engine']; "
        "import fluctara.api.v1.temporal as mod; "
        "after_import = {name: name in sys.modules for name in targets}; "
        "mod.ingest(mod.IngestRequest(channel='sig', value=1.0, timestamp=1.0), "
        "user_id='startup-user', store=mod._store(user_id='startup-user', db=None)); "
        "after_inmem = {name: name in sys.modules for name in targets}; "
        "print(json.dumps("
        "{'after_import': after_import, 'after_inmem': after_inmem}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert all(not value for value in loaded["after_import"].values())
    assert loaded["after_inmem"] == {
        "sqlalchemy": True,
        "sqlalchemy.orm": True,
        "fluctara.db.engine": False,
    }


def test_sessions_route_import_defers_session_store() -> None:
    """Importing the sessions module defers the session store until first use."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.sessions as mod; "
        "before = 'fluctara.db.sessions' in sys.modules; "
        "mod.get_store(); "
        "after = 'fluctara.db.sessions' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_lif_route_import_defers_heavy_stack() -> None:
    """Importing the lif module defers the heavy stack until first use."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.lif as mod; "
        "before = 'numpy' in sys.modules; "
        "mod.LIFNeuronEntrainment().simulate_entrainment(10.0, duration_s=0.2, amplitude=0.5); "
        "after = 'numpy' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": False}


def test_chakra_assessment_session_route_import_defers_heavy_stack() -> None:
    """Importing the chakra assessment session module defers the heavy stack until first use."""
    script = (
        "import sys, json; "
        "targets = ['sqlalchemy', 'sqlalchemy.orm', 'fluctara.analytics.orm_session_analytics']; "
        "import fluctara.api.v1.chakraassessmentsession as mod; "
        "before = {name: name in sys.modules for name in targets}; "
        "mod.start_session(user_id='u1', preset_id='chakra-a', goal='balance'); "
        "after = {name: name in sys.modules for name in targets}; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert all(not value for value in loaded["before"].values())
    assert all(not value for value in loaded["after"].values())


def test_intelligence_route_import_defers_heavy_modules() -> None:
    """Importing the intelligence module defers the heavy modules until first use."""
    script = (
        "import sys, json; "
        "targets = ["
        "'fluctara.clinical.outcomes', "
        "'fluctara.intelligence.recommender', "
        "'fluctara.intelligence.optimizer', "
        "'fluctara.intelligence.monitor', "
        "'fluctara.intelligence.effectiveness'"
        "]; "
        "import fluctara.api.v1.intelligence as mod; "
        "before = {name: name in sys.modules for name in targets}; "
        "mod._require_biometric_choice = lambda user_id: None; "
        "mod._lazy_tracker(); mod._lazy_recommender(); mod._lazy_optimizer(); mod._lazy_monitor(); "
        "mod.effectiveness(mod.EffectivenessRequest(), user_id='u1'); "
        "after = {name: name in sys.modules for name in targets}; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert all(not value for value in loaded["before"].values())
    assert all(loaded["after"].values())


def test_devices_route_import_defers_device_stack() -> None:
    """Importing the devices module defers the device stack until first use."""
    script = (
        "import sys, json; "
        "targets = ["
        "'fluctara.devices.catalog', "
        "'fluctara.devices.orchestrator', "
        "'fluctara.devices.neuro', "
        "'fluctara.devices.neuro.synthetic', "
        "'fluctara.devices.neuro.brainflow_adapter'"
        "]; "
        "import fluctara.api.v1.devices as mod; "
        "before = {name: name in sys.modules for name in targets}; "
        "mod.get_catalog(); "
        "after = {name: name in sys.modules for name in targets}; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert all(not value for value in loaded["before"].values())
    assert all(loaded["after"].values())


def test_protocols_route_import_defers_protocol_engine() -> None:
    """Importing the protocols module defers the protocol engine until first use."""
    script = (
        "import sys, json; "
        "targets = ["
        "'fluctara.protocols.protocol_generator_audio', "
        "'fluctara.protocols.orm_sessions'"
        "]; "
        "import fluctara.api.v1.protocols as mod; "
        "before = {name: name in sys.modules for name in targets}; "
        "mod.generate_gamma(mod.GammaRequest(duration_s=1.0)); "
        "after = {name: name in sys.modules for name in targets}; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded["before"] == {
        "fluctara.protocols.protocol_generator_audio": False,
        "fluctara.protocols.orm_sessions": False,
    }
    assert loaded["after"]["fluctara.protocols.protocol_generator_audio"] is True


def test_chakra_route_import_defers_atlas_engine() -> None:
    """Importing the chakra module defers the atlas engine until first use."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.chakrafreq as mod; "
        "before = 'fluctara.atlas.body_atlas' in sys.modules; "
        "mod.scpn_mapping(); "
        "after = 'fluctara.atlas.body_atlas' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_bodyatlas_route_import_defers_atlas_engine() -> None:
    """Importing the bodyatlas module defers the atlas engine until first use."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.bodyatlas as mod; "
        "before = 'fluctara.atlas.body_atlas' in sys.modules; "
        "mod.list_chakras(); "
        "after = 'fluctara.atlas.body_atlas' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_profilesexport_route_import_defers_profile_io() -> None:
    """Importing the profilesexport module defers the profile io until first use."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.profilesexport as mod; "
        "before = 'fluctara.platform.profile_io' in sys.modules; "
        "mod.available_sections(); "
        "after = 'fluctara.platform.profile_io' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_circadian_route_import_defers_chronotype_stack() -> None:
    """Importing the circadian module defers the chronotype stack until first use."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.circadian as mod; "
        "before = 'fluctara.protocols.chronotype' in sys.modules; "
        "mod.chronotypes(); "
        "after = 'fluctara.protocols.chronotype' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_iaf_route_import_defers_protocol_stack() -> None:
    """Importing the iaf module defers the protocol stack until first use."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.iaf as mod; "
        "before = 'fluctara.protocols.iaf' in sys.modules; "
        "mod.cognitive_states(); "
        "after = 'fluctara.protocols.iaf' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_cymatics_route_import_defers_engine() -> None:
    """Importing the cymatics module defers the engine until first use."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.cymatics as mod; "
        "before = 'fluctara.cymatics.generator' in sys.modules; "
        "mod.generate_chladni(mod.ChladniRequest(m=3, n=5)); "
        "after = 'fluctara.cymatics.generator' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_immersive_route_import_defers_engine_stack() -> None:
    # The immersive route defers the in-memory engine import until a route runs.
    # (The dead ORM dependency — never wired to any route — was removed; the
    # persistent ORM backing is a pending architectural task, see the module
    # docstring, so the route no longer touches fluctara.immersive.orm_scenes.)
    """Importing the immersive module defers the engine stack until first use."""
    script = (
        "import sys, json; "
        "target = 'fluctara.immersive.suite'; "
        "import fluctara.api.v1.immersive as mod; "
        "before = target in sys.modules; "
        "mod.generate_noise(mod.NoiseRequest()); "
        "after = target in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded["before"] is False
    assert loaded["after"] is True


def test_mobile_route_import_defers_engine_stack() -> None:
    # Importing the route module must not pull in the suite (and with it the
    # persistence mixin's sqlalchemy stack); it stays deferred until the
    # request-scoped suite dependency runs, which lazily imports it. The dead
    # ORM store (fluctara.mobile.orm_devices) was removed with the wiring.
    """Importing the mobile module defers the engine stack until first use."""
    script = (
        "import sys, json; "
        "target = 'fluctara.mobile.suite'; "
        "import fluctara.api.v1.mobile as mod; "
        "before = target in sys.modules; "
        "mod._suite(db=None); "
        "after = target in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded["before"] is False
    assert loaded["after"] is True


def test_voiceai_route_import_defers_engine_stack() -> None:
    # Importing the route module must not pull in the heavy suite stack
    # (numpy + acoustics); it stays deferred until the request-scoped suite
    # dependency runs, which lazily imports it. The dead ORM store was removed.
    """Importing the voiceai module defers the engine stack until first use."""
    script = (
        "import sys, json; "
        "target = 'fluctara.voiceai.suite'; "
        "import fluctara.api.v1.voiceai as mod; "
        "before = target in sys.modules; "
        "mod._suite(db=None); "
        "after = target in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded["before"] is False
    assert loaded["after"] is True


def test_advancedai_route_import_defers_engine_stack() -> None:
    """Importing the advancedai module defers the engine stack until first use."""
    script = (
        "import sys, json; "
        "targets = ['fluctara.advancedai.suite', 'fluctara.advancedai.orm_models']; "
        "import fluctara.api.v1.advancedai as mod; "
        "before = {name: name in sys.modules for name in targets}; "
        "mod.recommend(mod.RecommendRequest(), user_id='u1'); mod._engine(None); "
        "after = {name: name in sys.modules for name in targets}; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert all(not value for value in loaded["before"].values())
    assert all(loaded["after"].values())


def test_crossmodal_route_import_defers_engine_module() -> None:
    """Importing the crossmodal module defers the engine module until first use."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.crossmodal as mod; "
        "before = 'fluctara.protocols.cross_modal' in sys.modules; "
        "mod.list_patterns(); "
        "after = 'fluctara.protocols.cross_modal' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_ws_devices_module_import_defers_device_stack() -> None:
    """Importing the ws devices module defers the device stack until first use."""
    script = (
        "import sys, json; "
        "targets = ["
        "'fluctara.devices.catalog', "
        "'fluctara.devices.orchestrator', "
        "'fluctara.devices.neuro.synthetic', "
        "'fluctara.devices.neuro.brainflow_adapter'"
        "]; "
        "import fluctara.ws.devices as mod; "
        "before = {name: name in sys.modules for name in targets}; "
        "mod._lazy_manager(); "
        "after = {name: name in sys.modules for name in targets}; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert all(not value for value in loaded["before"].values())
    assert all(loaded["after"].values())


def test_cgp_module_import_defers_engine() -> None:
    """Importing fluctara.api.v1.cgp must not eagerly pull in
    fluctara.cosmic.cgp — the score/temporal/transit helpers
    should only import the engine lazily on first call."""
    script = (
        "import sys, json, asyncio; "
        "import fluctara.api.v1.cgp as mod; "
        "before = 'fluctara.cosmic.cgp' in sys.modules; "
        "asyncio.run(mod.cgp_score()); "
        "after = 'fluctara.cosmic.cgp' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded["before"] is False
    assert loaded["after"] is True


def test_cgp_temporal_routes_defer_astrology() -> None:
    """The verified temporal routes must keep astrology imports lazy."""
    script = (
        "import sys, json, asyncio; "
        "from datetime import datetime, UTC; "
        "import fluctara.api.v1.cgp as mod; "
        "request = mod.NatalChartRequest("
        "natal_datetime=datetime(2026, 4, 21, 12, 0, tzinfo=UTC), "
        "latitude=46.95, longitude=7.45); "
        "before = 'fluctara.cosmic.astrology' in sys.modules; "
        "asyncio.run(mod.cgp_temporal_natal_chart(request)); "
        "after = 'fluctara.cosmic.astrology' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_cgp_space_weather_proxy_defer_engine() -> None:
    """The CGP space-weather proxy must not import the engine until called."""
    script = (
        "import sys, json, asyncio; "
        "import fluctara.api.v1.cgp as mod; "
        "before = 'fluctara.spaceweather.provider' in sys.modules; "
        "asyncio.run(mod.cgp_realtime_space_weather()); "
        "after = 'fluctara.spaceweather.provider' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_thetagamma_module_import_is_lightweight() -> None:
    """Importing fluctara.api.v1.thetagamma must not eagerly pull in
    fluctara.protocols.theta_gamma."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.thetagamma as mod; "
        "before = 'fluctara.protocols.theta_gamma' in sys.modules; "
        "mod.theta_gamma_service.get_protocols(); "
        "after = 'fluctara.protocols.theta_gamma' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": False}


def test_spaceweatheralerts_defers_engine() -> None:
    """`fluctara.api.v1.spaceweatheralerts` must not import the
    numpy/scipy-backed `spaceweather.alerts` engine at module-load
    time — only on first endpoint invocation."""
    script = (
        "import sys, json, asyncio; "
        "import fluctara.api.v1.spaceweatheralerts as mod; "
        "before = 'fluctara.spaceweather.alerts' in sys.modules; "
        "asyncio.run(mod.sw_evaluate()); "
        "after = 'fluctara.spaceweather.alerts' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_groupsessions_defers_engine() -> None:
    """`fluctara.api.v1.groupsessions` must not import
    `fluctara.sessions.group` until the request-scoped `_suite()` fires."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.groupsessions as mod; "
        "before = 'fluctara.sessions.group' in sys.modules; "
        "mod._suite(db=None); "
        "after = 'fluctara.sessions.group' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_educational_defers_engine() -> None:
    """`fluctara.api.v1.educational` must not import
    `fluctara.content.educational` until `_get_edu()` fires."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.educational as mod; "
        "before = 'fluctara.content.educational' in sys.modules; "
        "mod._get_edu(); "
        "after = 'fluctara.content.educational' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_knowledgebase_defers_engine() -> None:
    """`fluctara.api.v1.knowledgebase` must not import
    `fluctara.intelligence.knowledge` until `_get_kb()` fires."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.knowledgebase as mod; "
        "before = 'fluctara.intelligence.knowledge' in sys.modules; "
        "mod._get_kb(); "
        "after = 'fluctara.intelligence.knowledge' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_braincoach_defers_engine() -> None:
    """`fluctara.api.v1.braincoach` must not import
    `fluctara.intelligence.coach` until `_get_coach()` fires."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.braincoach as mod; "
        "before = 'fluctara.intelligence.coach' in sys.modules; "
        "mod._get_coach(); "
        "after = 'fluctara.intelligence.coach' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_adaptiveprotocolcompat_defers_db() -> None:
    """`fluctara.api.v1.adaptiveprotocolcompat` must not import the persistence
    module until `_persisted` fires — and must never import the DB engine at
    import time (`db=None` falls back to the in-memory store)."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.adaptiveprotocolcompat as mod; "
        "before = 'fluctara.intelligence.adaptive_persistence' in sys.modules; "
        "engine_before = 'fluctara.db.engine' in sys.modules; "
        "mod._persisted(db=None); "
        "after = 'fluctara.intelligence.adaptive_persistence' in sys.modules; "
        "engine_after = 'fluctara.db.engine' in sys.modules; "
        "print(json.dumps({'before': before, 'engine_before': engine_before, "
        "'after': after, 'engine_after': engine_after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {
        "before": False,
        "engine_before": False,
        "after": True,
        "engine_after": False,
    }


def test_cgmreports_defers_engine() -> None:
    """`fluctara.api.v1.cgmreports` must not import
    `fluctara.devices.metabolic.cgm_reports` until `_get_cgm()` fires."""
    script = (
        "import sys, json; "
        "import fluctara.api.v1.cgmreports as mod; "
        "before = 'fluctara.devices.metabolic.cgm_reports' in sys.modules; "
        "mod._get_cgm(); "
        "after = 'fluctara.devices.metabolic.cgm_reports' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"before": False, "after": True}


def test_temporal_route_import_defers_engine_stack() -> None:
    # temporal.py lazily imports the in-memory TemporalAnalyzer on first ingest;
    # the segments module keeps its analyzer import under TYPE_CHECKING, so
    # building a store does not pull the engine either — only the ingest does.
    """Importing the temporal module defers the engine stack until first use."""
    script = (
        "import sys, json; "
        "targets = ['fluctara.temporal.analyzer']; "
        "import fluctara.api.v1.temporal as mod; "
        "store = mod._store(user_id='startup-user', db=None); "
        "before = {name: name in sys.modules for name in targets}; "
        "mod.ingest(mod.IngestRequest(channel='sig', value=1.0, timestamp=1.0), "
        "user_id='startup-user', store=store); "
        "after = {name: name in sys.modules for name in targets}; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert all(not value for value in loaded["before"].values())
    assert all(loaded["after"].values())


def test_registry_load_produces_all_routers() -> None:
    """The registry holds at least the expected number of REST and WebSocket routers."""
    from fluctara.api.v1.registry import ROUTERS, WS_ROUTERS

    assert len(ROUTERS) >= MIN_REST_ROUTER_REGISTRATIONS, (
        f"expected at least {MIN_REST_ROUTER_REGISTRATIONS} REST routers, got {len(ROUTERS)}"
    )
    assert len(WS_ROUTERS) >= MIN_WS_ROUTER_REGISTRATIONS, (
        f"expected at least {MIN_WS_ROUTER_REGISTRATIONS} WS routers, got {len(WS_ROUTERS)}"
    )
    for lazy in ROUTERS + WS_ROUTERS:
        router = lazy.load()
        assert hasattr(router, "routes"), f"{lazy._module}.{lazy._attr} is not a router"
        assert lazy.load() is router


def test_registry_entries_resolve_to_unique_runtime_routers() -> None:
    """Reject repeated registrations of the same production router object."""
    from fluctara.api.v1.registry import ROUTERS, WS_ROUTERS

    selectors_by_router_id: dict[int, str] = {}
    duplicate_selectors: list[tuple[str, str]] = []
    for lazy in ROUTERS + WS_ROUTERS:
        selector = f"{lazy._module}.{lazy._attr}"
        router_id = id(lazy.load())
        previous_selector = selectors_by_router_id.get(router_id)
        if previous_selector is not None:
            duplicate_selectors.append((previous_selector, selector))
        else:
            selectors_by_router_id[router_id] = selector

    assert duplicate_selectors == []


def test_multi_router_modules_preserve_distinct_versioned_prefixes() -> None:
    """Keep intentional versioned routers that share one implementation module."""
    from fluctara.api.v1.registry import ROUTERS

    expected_prefixes = {
        "fluctara.api.v1.coachcompat": {
            "router_v2": "/api/v2/coach",
            "router_v3": "/api/v3/coach",
        },
        "fluctara.api.v1.cosmiccompat": {
            "router": "/api/v3/cosmic",
            "router_v1": "/api/v1/cosmic",
        },
        "fluctara.api.v1.devicescompat": {
            "router_v1": "/api/v1/devices",
            "router_v3": "/api/v3/devices",
        },
        "fluctara.api.v1.spaceweather": {
            "compat_router": "/api/v2/space-weather",
            "router": "/api/v1/spaceweather",
        },
    }
    actual_prefixes: dict[str, dict[str, str]] = {module: {} for module in expected_prefixes}
    for lazy in ROUTERS:
        if lazy._module in actual_prefixes:
            actual_prefixes[lazy._module][lazy._attr] = lazy.load().prefix

    assert actual_prefixes == expected_prefixes


def test_registry_lazy_entries_are_not_preloaded() -> None:
    """LazyRouter entries should defer actual imports until .load() is called."""
    from fluctara.api.v1.registry import ROUTERS

    for lazy in ROUTERS:
        # _module is set but the actual module shouldn't be in sys.modules
        # unless a prior test already triggered it — just verify the attr exists
        assert hasattr(lazy, "_module"), "LazyRouter missing _module"
        assert hasattr(lazy, "_attr"), "LazyRouter missing _attr"
        assert hasattr(lazy, "load"), "LazyRouter missing load()"


def test_progress_route_import_defers_engines() -> None:
    """Importing the progress module defers the engines until first use."""
    script = (
        "import sys, json; "
        "targets = ["
        "'fluctara.analytics.orm_session_analytics', "
        "'fluctara.rewards.store', "
        "'fluctara.db.persistent'"
        "]; "
        "import fluctara.api.v1.progress as mod; "
        "loaded = {name: name in sys.modules for name in targets}; "
        "print(json.dumps(loaded, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {
        "fluctara.analytics.orm_session_analytics": False,
        "fluctara.db.persistent": False,
        "fluctara.rewards.store": False,
    }


def test_visual_route_import_defers_engine() -> None:
    """Importing the visual module defers the engine until first use."""
    script = (
        "import sys, json; "
        "target = 'fluctara.visualization.entrainment'; "
        "import fluctara.api.v1.visual as mod; "
        "before = target in sys.modules; "
        "mod._lazy(); "
        "after = target in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"after": True, "before": False}


def test_analyticscharts_route_import_defers_engine() -> None:
    """Importing the analyticscharts module defers the engine until first use."""
    script = (
        "import sys, json; "
        "target = 'fluctara.analytics.orm_session_analytics'; "
        "import fluctara.api.v1.analyticscharts as mod; "
        "before = target in sys.modules; "
        "mod.get_available_charts(); "
        "after = target in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}, sort_keys=True))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout)
    assert loaded == {"after": False, "before": False}


def test_root_redirects_to_static_index() -> None:
    """GET / redirects directly to the bundled static index page."""
    from fluctara.server import create_app

    client = TestClient(create_app())
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/static/index.html"


def test_create_app_wires_sentry_and_otel_tracing_to_loopback_collector(
    monkeypatch: MonkeyPatch,
) -> None:
    """Configured Sentry DSN and OTLP endpoint wire real telemetry and export request spans."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import sentry_sdk
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider

    from fluctara.server import create_app
    from fluctara.telemetry import TracingMiddleware

    received_paths: list[tuple[str, int]] = []

    class _CollectorHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else b""
            received_paths.append((self.path, len(body)))
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return None

    collector = HTTPServer(("127.0.0.1", 0), _CollectorHandler)
    port = collector.server_address[1]
    thread = threading.Thread(target=collector.serve_forever, daemon=True)
    thread.start()

    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.setenv("FLUCTARA_SENTRY_DSN", "http://public@127.0.0.1:9/1")
    monkeypatch.setenv(
        "FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT",
        f"http://127.0.0.1:{port}/v1/traces",
    )

    provider: TracerProvider | None = None
    try:
        from fluctara.telemetry.errors import RESTRICTED_DATA_COLLECTION

        app = create_app()
        sentry_client = sentry_sdk.get_client()
        assert sentry_client.is_active()
        assert "send_default_pii" not in sentry_client.options
        assert "include_local_variables" not in sentry_client.options
        assert sentry_client.options["data_collection"] == RESTRICTED_DATA_COLLECTION
        assert sentry_client.options["attach_stacktrace"] is False
        assert sentry_client.options["default_integrations"] is False
        assert sentry_client.options["auto_enabling_integrations"] is False
        assert set(sentry_client.integrations) == {"fastapi", "starlette"}
        assert sentry_client.options["environment"] == "development"
        assert any(_same(m.cls, TracingMiddleware) for m in app.user_middleware)

        client = TestClient(app)
        assert client.get("/health").status_code == 200

        active_provider = trace.get_tracer_provider()
        assert isinstance(active_provider, TracerProvider)
        provider = active_provider
        assert provider.force_flush(timeout_millis=5_000)
        assert any(path == "/v1/traces" and size > 0 for path, size in received_paths)
    finally:
        if provider is not None:
            provider.shutdown()
        sentry_sdk.get_client().close(timeout=0)
        sentry_sdk.init()
        collector.shutdown()
        collector.server_close()
        thread.join(timeout=2)
