# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable actual purchase-to-download API runtime
"""Serve real catalogue, checkout, webhook, replay-store and delivery routes for Chain C4."""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import math
import os
import secrets
import socket
import struct
import sys
import threading
import wave
from collections.abc import MutableMapping, Sequence
from datetime import UTC, datetime, timedelta
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from fluctara.db.engine import sqlite_url_for_path

DEFAULT_API_PORT = 8821
DEFAULT_APP_ORIGIN = "http://localhost:3121"
MERCHANT_ID = "merchant.c4.fluctara"
PROGRAMME_ID = "instant-calm"
PROGRAMME_SLUG = "instant-calm"
PROGRAMME_TITLE = "Instant Calm"
PROGRAMME_VERSION = "1.0.0"
SKU_ID = "instant-calm-audio"
ASSET_ID = "asset-instant-calm-wav"
POLAR_PRODUCT_ID = "polar-product-instant-calm-audio"
POLAR_PREMIUM_MONTHLY_PRODUCT_ID = "polar-product-premium-monthly"
OFFER_CURRENCY = "EUR"
OFFER_UNIT_AMOUNT_MINOR = 400
REPO_ROOT = Path(__file__).resolve().parents[2]
PUBLIC_SITE_DIR = REPO_ROOT / "docs" / "site"


def validate_app_origin(raw: str) -> tuple[str, str]:
    """Validate the browser origin used for cookies, CORS and purchase access links.

    Parameters
    ----------
    raw : str
        Browser origin such as ``http://localhost:3121``.

    Returns
    -------
    tuple[str, str]
        Canonical origin and comma-separated CORS origins including loopback IP.

    Raises
    ------
    ValueError
        The origin is malformed, carries a path or credentials, or uses a
        non-localhost host.
    """
    normalised = raw.strip().rstrip("/")
    parsed = urlsplit(normalised)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("app origin contains an invalid port") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("app origin must be an absolute http(s) origin without a path")
    if parsed.hostname.lower() != "localhost":
        raise ValueError("purchase-to-download runtime requires a localhost app origin")
    cors_entries = [normalised]
    loopback = (
        f"{parsed.scheme}://127.0.0.1:{port}"
        if port is not None
        else f"{parsed.scheme}://127.0.0.1"
    )
    if loopback not in cors_entries:
        cors_entries.append(loopback)
    return normalised, ",".join(cors_entries)


def validate_public_site(site_dir: Path = PUBLIC_SITE_DIR) -> Path:
    """Verify the built public storefront exists before starting the runtime.

    Parameters
    ----------
    site_dir : Path
        Directory containing the built public catalogue HTML files.

    Returns
    -------
    Path
        Resolved directory ready to serve read-only over loopback.

    Raises
    ------
    RuntimeError
        Required catalogue or programme offer pages are absent.
    """
    resolved = site_dir.resolve()
    required = (
        resolved / "programmes" / "index.html",
        resolved / "programmes" / "instant-calm" / "index.html",
    )
    for page in required:
        if not page.is_file():
            raise RuntimeError(f"built public storefront page is missing: {page}")
    return resolved


def _render_paid_wav_bytes() -> bytes:
    """Build a deterministic stereo 44.1 kHz 16-bit PCM WAV deliverable."""
    sample_rate = 44_100
    frame_count = sample_rate
    pcm = bytearray(frame_count * 4)
    offset = 0
    for index in range(frame_count):
        t = index / sample_rate
        left = int(round(0.35 * 32_767 * math.sin(2.0 * math.pi * 432.0 * t)))
        right = int(round(0.35 * 32_767 * math.sin(2.0 * math.pi * 442.0 * t)))
        struct.pack_into("<hh", pcm, offset, left, right)
        offset += 4
    buffer = BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(bytes(pcm))
    return buffer.getvalue()


class _QuietStaticHandler(SimpleHTTPRequestHandler):
    """Serve static public-site files without per-request stderr noise."""

    def log_message(self, format: str, *args: object) -> None:
        """Suppress routine HTTP access logs."""
        del format, args


class _PolarSandboxBoundary:
    """Loopback payment-provider sandbox server for offline test-mode checkouts.

    Only the external payment provider sits behind this loopback boundary; all
    Fluctara API routes, ``PolarProvider`` validation, Standard Webhooks
    verification, fulfilment, replay storage, and file delivery run unmodified.
    """

    def __init__(self, *, access_token: str) -> None:
        """Initialise the sandbox boundary bound to one ephemeral access token."""
        self._access_token = access_token
        self._lock = threading.Lock()
        self._counter = 0
        self._checkouts: dict[str, dict[str, Any]] = {}
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._make_handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        """Return the loopback HTTP base URL of this sandbox boundary."""
        return f"http://127.0.0.1:{self._server.server_port}"

    def start(self) -> None:
        """Start serving loopback Polar sandbox requests on a daemon thread."""
        self._thread.start()

    def close(self) -> None:
        """Stop and close the loopback Polar sandbox server."""
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5.0)

    def _create_checkout(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Validate a checkout request and return a sandbox checkout session."""
        products = payload.get("products")
        if not isinstance(products, list) or len(products) != 1 or not isinstance(products[0], str):
            return HTTPStatus.UNPROCESSABLE_ENTITY, {"detail": "products must carry one product id"}
        product_id = products[0]
        if product_id == POLAR_PRODUCT_ID:
            amount = OFFER_UNIT_AMOUNT_MINOR
            default_currency = OFFER_CURRENCY.lower()
        elif product_id == POLAR_PREMIUM_MONTHLY_PRODUCT_ID:
            amount = 1900
            default_currency = "eur"
        else:
            return HTTPStatus.NOT_FOUND, {"detail": "unknown sandbox product"}
        raw_currency = payload.get("currency", default_currency)
        currency = str(raw_currency).strip().lower()
        if len(currency) != 3 or not currency.isalpha():
            return HTTPStatus.UNPROCESSABLE_ENTITY, {"detail": "invalid currency"}
        with self._lock:
            self._counter += 1
            serial = self._counter
            checkout_id = f"polar-sandbox-checkout-{serial}-{secrets.token_hex(6)}"
            client_secret = f"polar_c_sandbox_{serial}_{secrets.token_hex(8)}"
            expires_at = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
            response = {
                "id": checkout_id,
                "status": "open",
                "amount": amount,
                "discount_amount": 0,
                "currency": currency,
                "product_id": product_id,
                "url": f"https://sandbox.polar.sh/checkout/{client_secret}",
                "expires_at": expires_at,
                "metadata": payload.get("metadata", {}),
                "external_customer_id": payload.get("external_customer_id"),
            }
            self._checkouts[checkout_id] = response
            return HTTPStatus.CREATED, response

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        """Build a request handler bound to this sandbox instance."""
        boundary = self

        class _Handler(BaseHTTPRequestHandler):
            """Handle sandbox checkout creation and customer-state reads."""

            def log_message(self, format: str, *args: object) -> None:
                """Suppress routine HTTP access logs."""
                del format, args

            def _authorised(self) -> bool:
                expected = f"Bearer {boundary._access_token}"
                presented = self.headers.get("Authorization", "")
                return hmac.compare_digest(presented, expected)

            def _send_json(self, status: int, body: dict[str, Any]) -> None:
                encoded = json.dumps(body, separators=(",", ":")).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def handle_post(self) -> None:
                """Create one sandbox checkout session on ``POST /v1/checkouts/``."""
                if not self._authorised():
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"detail": "unauthorized"})
                    return
                if self.path.rstrip("/") != "/v1/checkouts":
                    self._send_json(HTTPStatus.NOT_FOUND, {"detail": "not found"})
                    return
                raw_length = self.headers.get("Content-Length", "0")
                try:
                    length = int(raw_length)
                    raw_body = self.rfile.read(length)
                    payload = json.loads(raw_body.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"detail": "invalid json"})
                    return
                if not isinstance(payload, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"detail": "object required"})
                    return
                status, response = boundary._create_checkout(payload)
                self._send_json(status, response)

            def handle_get(self) -> None:
                """Return empty customer state so Polar-mode subscription checks stay clean."""
                if not self._authorised():
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"detail": "unauthorized"})
                    return
                if self.path.startswith("/v1/customers/external/") and self.path.endswith("/state"):
                    self._send_json(HTTPStatus.NOT_FOUND, {"detail": "customer not found"})
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"detail": "not found"})

        for method_name, handler in (
            ("do_POST", _Handler.handle_post),
            ("do_GET", _Handler.handle_get),
        ):
            setattr(_Handler, method_name, handler)

        return _Handler


class _LoopbackPolarTransport(httpx.BaseTransport):
    """Forward only ``https://sandbox-api.polar.sh`` calls to loopback."""

    def __init__(self, target_base_url: str) -> None:
        """Create a forwarding transport pinned to ``target_base_url``."""
        self._target = urlsplit(target_base_url)
        self._inner = httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Rewrite only the sandbox Polar API host to the loopback boundary."""
        if request.url.scheme != "https" or request.url.host != "sandbox-api.polar.sh":
            raise httpx.ConnectError(f"unexpected external provider host: {request.url.host}")
        rewritten_url = request.url.copy_with(
            scheme=self._target.scheme,
            host=self._target.hostname or "127.0.0.1",
            port=self._target.port,
        )
        forwarded = httpx.Request(
            method=request.method,
            url=rewritten_url,
            headers=request.headers,
            content=request.content,
            extensions=request.extensions,
        )
        return self._inner.handle_request(forwarded)

    def close(self) -> None:
        """Close underlying loopback HTTP connections."""
        self._inner.close()


def _start_public_site_server(site_dir: Path) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    """Start a quiet read-only loopback server for ``docs/site``."""
    handler = partial(_QuietStaticHandler, directory=str(site_dir))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def _seed_accounts_and_catalogue(asset_root: Path) -> dict[str, Any]:
    """Seed verified buyer, bystander, operator and the Instant Calm catalogue offer.

    Zero orders, checkouts, entitlements, download grants, delivery tickets,
    or webhook replay rows are pre-seeded so Chain C4 proves every transition
    from a clean baseline.
    """
    from fluctara.contracts.programme_catalogue import (
        AssetRole,
        EvidenceCeiling,
        ProgrammeAssetCreate,
        ProgrammeCreate,
        ProgrammeLifecycle,
        ProgrammeSkuCreate,
        ProgrammeVersionCreate,
        ProgrammeVersionTransition,
        TaxBehaviour,
    )
    from fluctara.db.engine import get_session
    from fluctara.platform.user_store_provider import get_user_store
    from fluctara.programmes.store import ProgrammeStore

    users = get_user_store()
    buyer_password = secrets.token_urlsafe(24)
    buyer = users.create_user(
        "c4-buyer@fluctara.test",
        "Chain C4 Buyer",
        buyer_password,
        email_verified=True,
    )
    bystander_password = secrets.token_urlsafe(24)
    bystander = users.create_user(
        "c4-bystander@fluctara.test",
        "Chain C4 Bystander",
        bystander_password,
        email_verified=True,
    )
    operator_password = secrets.token_urlsafe(24)
    operator = users.create_user(
        "c4-operator@fluctara.test",
        "Chain C4 Operator",
        operator_password,
        email_verified=True,
    )
    os.environ["FLUCTARA_OPERATOR_USERS"] = operator.id

    wav_bytes = _render_paid_wav_bytes()
    asset_sha256 = hashlib.sha256(wav_bytes).hexdigest()
    custody_path = asset_root / asset_sha256[:2] / asset_sha256
    custody_path.parent.mkdir(parents=True, exist_ok=True)
    custody_path.write_bytes(wav_bytes)

    with get_session() as db:
        store = ProgrammeStore(db)
        store.create_programme(
            MERCHANT_ID,
            operator.id,
            ProgrammeCreate(
                idempotency_key="c4.seed.programme.instant-calm",
                programme_id=PROGRAMME_ID,
                slug=PROGRAMME_SLUG,
                title=PROGRAMME_TITLE,
            ),
        )
        store.create_version(
            MERCHANT_ID,
            operator.id,
            PROGRAMME_ID,
            ProgrammeVersionCreate(
                idempotency_key="c4.seed.version.instant-calm.1.0.0",
                expected_revision=1,
                version=PROGRAMME_VERSION,
                name="Instant Calm — Audio",
                description="Ten-minute structured alpha-band audio deliverable.",
                locales=("en-GB", "en-US"),
                compatibility=("audio.stereo",),
                evidence_ceiling=EvidenceCeiling.TECHNICAL_ONLY,
            ),
        )
        store.transition_version(
            MERCHANT_ID,
            operator.id,
            PROGRAMME_ID,
            PROGRAMME_VERSION,
            ProgrammeVersionTransition(
                idempotency_key="c4.seed.activate.instant-calm.1.0.0",
                expected_revision=2,
                target=ProgrammeLifecycle.ACTIVE,
                reason="Activate Chain C4 catalogue deliverable",
            ),
        )
        store.add_asset(
            MERCHANT_ID,
            operator.id,
            PROGRAMME_ID,
            ProgrammeAssetCreate(
                idempotency_key="c4.seed.asset.instant-calm.wav",
                expected_revision=3,
                asset_id=ASSET_ID,
                version=PROGRAMME_VERSION,
                role=AssetRole.SOURCE_MASTER,
                artifact_sha256=asset_sha256,
                media_type="audio/wav",
                byte_length=len(wav_bytes),
            ),
        )
        store.add_sku(
            MERCHANT_ID,
            operator.id,
            PROGRAMME_ID,
            ProgrammeSkuCreate(
                idempotency_key="c4.seed.sku.instant-calm.eur",
                expected_revision=4,
                sku_id=SKU_ID,
                version=PROGRAMME_VERSION,
                currency=OFFER_CURRENCY,
                unit_amount_minor=OFFER_UNIT_AMOUNT_MINOR,
                tax_behaviour=TaxBehaviour.EXCLUSIVE,
            ),
        )

    return {
        "buyer": {
            "id": buyer.id,
            "email": buyer.email,
            "password": buyer_password,
        },
        "bystander": {
            "id": bystander.id,
            "email": bystander.email,
            "password": bystander_password,
        },
        "operator": {
            "id": operator.id,
            "email": operator.email,
            "password": operator_password,
        },
        "asset_sha256": asset_sha256,
        "asset_byte_length": len(wav_bytes),
        "asset_path": str(custody_path),
    }


def configure_runtime_environment(
    *,
    temp_dir: Path,
    app_origin: str,
    cors_origins: str,
    polar_base_url: str,
    polar_access_token: str,
    polar_webhook_secret: str,
    env: MutableMapping[str, str] | None = None,
) -> dict[str, Path]:
    """Strip inherited provider/telemetry/store vars and apply C4 store paths.

    Parameters
    ----------
    temp_dir : Path
        Private temporary directory owned by ``disposable_runtime``.
    app_origin : str
        Validated ``localhost`` browser origin.
    cors_origins : str
        Comma-separated CORS allowlist derived from ``app_origin``.
    polar_base_url : str
        Loopback URL of the Polar sandbox boundary.
    polar_access_token : str
        Ephemeral bearer token accepted by the Polar sandbox boundary.
    polar_webhook_secret : str
        Ephemeral Standard Webhooks signing secret for C4.
    env : MutableMapping[str, str] | None, optional
        Environment mapping to isolate; mutates ``os.environ`` when omitted.

    Returns
    -------
    dict[str, Path]
        Mapping of disposable store paths and paid-custody directory under ``temp_dir``.
    """
    from tests.e2e.disposable_runtime import isolate_runtime_environment

    target = os.environ if env is None else env
    asset_root = (temp_dir / "paid-custody").resolve()
    asset_root.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {
        "auth_db": temp_dir / "auth.db",
        "runtime_db": temp_dir / "runtime.db",
        "billing_db": temp_dir / "billing.db",
        "webhook_replay_db": temp_dir / "webhook-replay.db",
        "mail_db": temp_dir / "mail.db",
        "rights_db": temp_dir / "rights.db",
        "delivery_db": temp_dir / "delivery.db",
        "asset_root": asset_root,
    }
    phi_key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    commerce_token_secret = secrets.token_urlsafe(40)

    isolate_runtime_environment(
        target,
        {
            "FLUCTARA_ENV": "development",
            "FLUCTARA_AUTH_SECRET": secrets.token_urlsafe(32),
            "FLUCTARA_AUTH_DB_PATH": str(paths["auth_db"]),
            "FLUCTARA_DB_URL": sqlite_url_for_path(paths["runtime_db"]),
            "FLUCTARA_ORM_DB_PATH": str(paths["runtime_db"]),
            "FLUCTARA_BILLING_DB_PATH": str(paths["billing_db"]),
            "FLUCTARA_SHARED_COUNTERS_DB_PATH": str(paths["webhook_replay_db"]),
            "FLUCTARA_MAIL_DB_PATH": str(paths["mail_db"]),
            "FLUCTARA_MAIL_TRANSPORT": "sink",
            "FLUCTARA_RIGHTS_DB_PATH": str(paths["rights_db"]),
            "FLUCTARA_DELIVERY_DB_PATH": str(paths["delivery_db"]),
            "FLUCTARA_PHI_ENCRYPTION_KEY": phi_key,
            "FLUCTARA_APP_BASE_URL": app_origin,
            "FLUCTARA_CORS_ORIGINS": cors_origins,
            "FLUCTARA_AUTH_RATE_LIMIT_REQUESTS": "100",
            "FLUCTARA_CATALOGUE_OWNER_ID": MERCHANT_ID,
            "FLUCTARA_COMMERCE_OWNER_ID": MERCHANT_ID,
            "FLUCTARA_COMMERCE_TOKEN_SECRET": commerce_token_secret,
            "FLUCTARA_COMMERCE_CHECKOUT_ENVIRONMENT": "sandbox",
            "FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN": polar_access_token,
            "FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET": polar_webhook_secret,
            "FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON": json.dumps({SKU_ID: POLAR_PRODUCT_ID}),
            "FLUCTARA_COMMERCE_DELIVERY_ASSETS_JSON": json.dumps({SKU_ID: [ASSET_ID]}),
            "FLUCTARA_COMMERCE_ASSET_ROOT": str(asset_root),
            "FLUCTARA_COMMERCE_PURCHASE_DOWNLOAD_URL": (
                f"{app_origin}/api/v1/public-purchases/downloads/"
            ),
            "FLUCTARA_COMMERCE_PURCHASE_ACCESS_URL": f"{app_origin}/purchase/access/",
            "FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL": "https://fluctara.test/purchase/confirmation",
            "FLUCTARA_COMMERCE_CHECKOUT_RETURN_URL": (
                "https://fluctara.test/programmes/instant-calm/"
            ),
            "POLAR_ACCESS_TOKEN": polar_access_token,
            "POLAR_WEBHOOK_SECRET": polar_webhook_secret,
            "POLAR_API_BASE": polar_base_url,
            "POLAR_PRODUCT_PREMIUM_MONTHLY": POLAR_PREMIUM_MONTHLY_PRODUCT_ID,
        },
    )
    return paths


def _bind_loopback(port: int) -> socket.socket:
    """Pre-bind a loopback TCP socket before writing runtime readiness state."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(64)
    return sock


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI options for the Chain C4 disposable backend runtime."""
    parser = argparse.ArgumentParser(
        description="Serve a disposable real backend for Chain C4 purchase-to-download E2E tests.",
    )
    parser.add_argument("--state", required=True, help="Exclusive state JSON path to create.")
    parser.add_argument("--port", type=int, default=DEFAULT_API_PORT, help="Loopback API port.")
    parser.add_argument(
        "--app-origin",
        default=DEFAULT_APP_ORIGIN,
        help="Localhost origin serving the frontend static export.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Boot the disposable real backend, public site and sandbox boundary for Chain C4."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    if str(REPO_ROOT / "src") not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / "src"))
    args = parse_args(argv)
    try:
        app_origin, cors_origins = validate_app_origin(args.app_origin)
    except ValueError as exc:
        print(f"purchase-to-download runtime refused invalid --app-origin: {exc}", file=sys.stderr)
        return 2

    try:
        site_dir = validate_public_site()
    except RuntimeError as exc:
        print(f"purchase-to-download runtime preflight failed: {exc}", file=sys.stderr)
        return 2

    from tests.e2e.disposable_runtime import disposable_runtime

    state_path = Path(args.state).resolve()
    try:
        with disposable_runtime(state_path, prefix="fluctara-c4-purchase-") as (temp_dir, output):
            polar_access_token = f"polar_c4_sandbox_{secrets.token_hex(16)}"
            polar_webhook_secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode(
                "ascii"
            )
            polar_boundary = _PolarSandboxBoundary(access_token=polar_access_token)
            polar_boundary.start()
            site_server, site_thread, public_site_url = _start_public_site_server(site_dir)
            transport = _LoopbackPolarTransport(polar_boundary.base_url)
            provider_client = httpx.Client(transport=transport)
            api_socket: socket.socket | None = None
            try:
                paths = configure_runtime_environment(
                    temp_dir=temp_dir,
                    app_origin=app_origin,
                    cors_origins=cors_origins,
                    polar_base_url=polar_boundary.base_url,
                    polar_access_token=polar_access_token,
                    polar_webhook_secret=polar_webhook_secret,
                )

                import uvicorn

                from fluctara.api.v1 import order_checkout, purchase_access
                from fluctara.commerce.provider import CheckoutEnvironment, PolarProvider
                from fluctara.config import (
                    commerce_checkout_environment,
                    commerce_checkout_return_url,
                    commerce_checkout_success_url,
                )
                from fluctara.db.engine import init_db
                from fluctara.server import create_app

                init_db()
                seeded = _seed_accounts_and_catalogue(paths["asset_root"])

                app = create_app()

                def _sandbox_provider() -> PolarProvider:
                    return PolarProvider(
                        access_token=polar_access_token,
                        webhook_secret=polar_webhook_secret,
                        success_url=commerce_checkout_success_url(),
                        return_url=commerce_checkout_return_url(),
                        client=provider_client,
                        environment=CheckoutEnvironment(commerce_checkout_environment()),
                    )

                app.dependency_overrides[order_checkout.payment_provider] = _sandbox_provider
                app.dependency_overrides[purchase_access.payment_provider] = _sandbox_provider

                api_socket = _bind_loopback(args.port)
                state_payload = {
                    "api_url": f"http://127.0.0.1:{args.port}",
                    "app_origin": app_origin,
                    "public_site_url": public_site_url,
                    "polar_sandbox_url": polar_boundary.base_url,
                    "merchant_id": MERCHANT_ID,
                    "polar_webhook_secret": polar_webhook_secret,
                    "polar_product_id": POLAR_PRODUCT_ID,
                    "programme_id": PROGRAMME_ID,
                    "programme_slug": PROGRAMME_SLUG,
                    "programme_version": PROGRAMME_VERSION,
                    "sku_id": SKU_ID,
                    "asset_id": ASSET_ID,
                    "asset_media_type": "audio/wav",
                    "asset_sha256": seeded["asset_sha256"],
                    "asset_byte_length": seeded["asset_byte_length"],
                    "asset_path": seeded["asset_path"],
                    "currency": OFFER_CURRENCY,
                    "unit_amount_minor": OFFER_UNIT_AMOUNT_MINOR,
                    "buyer": seeded["buyer"],
                    "bystander": seeded["bystander"],
                    "operator": seeded["operator"],
                    "stores": {name: str(path) for name, path in paths.items()},
                }
                output.write(json.dumps(state_payload, indent=2) + "\n")
                output.flush()

                config = uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=args.port,
                    log_level="warning",
                    access_log=False,
                )
                server = uvicorn.Server(config)
                server.run(sockets=[api_socket])
            finally:
                if api_socket is not None:
                    api_socket.close()
                provider_client.close()
                site_server.shutdown()
                site_server.server_close()
                site_thread.join(timeout=5.0)
                polar_boundary.close()
    except FileExistsError:
        print(
            f"Refusing to overwrite leftover runtime state file: {state_path}. "
            "Remove the stale state file from the previous crashed run before retrying.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
