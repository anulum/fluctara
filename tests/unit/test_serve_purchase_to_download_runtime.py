# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Chain C4 disposable runtime unit tests
"""Unit and live-subprocess tests for the Chain C4 purchase-to-download runtime."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from tests.e2e.serve_purchase_to_download_runtime import (
    ASSET_ID,
    MERCHANT_ID,
    OFFER_CURRENCY,
    OFFER_UNIT_AMOUNT_MINOR,
    PROGRAMME_ID,
    SKU_ID,
    configure_runtime_environment,
    validate_app_origin,
    validate_public_site,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = REPO_ROOT / "tests" / "e2e" / "serve_purchase_to_download_runtime.py"
_POISONED_EXTERNAL_ENV: dict[str, str] = {
    "FLUCTARA_SENTRY_DSN": "https://test@127.0.0.1:1/1",
    "FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:1/v1/traces",
    "FLUCTARA_HIBP_ENABLED": "true",
    "FLUCTARA_HIBP_RANGE_URL": "http://127.0.0.1:1/range",
    "FLUCTARA_REDIS_URL": "redis://127.0.0.1:1/0",
    "FLUCTARA_COMMERCE_OBJECT_ENDPOINT": "http://127.0.0.1:1/objects",
    "FLUCTARA_BABYLON_COSMIC_URL": "http://127.0.0.1:1/cosmic",
    "FLUCTARA_TERRA_API_KEY": "terra-fluctara-should-not-leak",
    "POLAR_EXTRA_LEAKED_KEY": "polar-extra-should-not-leak",
    "STRIPE_SECRET_KEY": "sk-test-should-not-leak",
    "TERRA_API_KEY": "terra-should-not-leak",
    "EMOTIV_CLIENT_SECRET": "emotiv-should-not-leak",
}


def _free_port() -> int:
    """Reserve and release an ephemeral loopback TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _subprocess_env() -> dict[str, str]:
    """Build a clean environment for spawning the C4 runtime script."""
    env = dict(os.environ)
    src = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = f"{src}:{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src
    return env


def test_validate_app_origin_accepts_localhost_and_adds_loopback_cors() -> None:
    """Accept a valid localhost origin and include its 127.0.0.1 sibling for CORS."""
    origin, cors = validate_app_origin("http://localhost:3121/")
    assert origin == "http://localhost:3121"
    assert cors == "http://localhost:3121,http://127.0.0.1:3121"


@pytest.mark.parametrize(
    "bad_origin",
    [
        "http://127.0.0.1:3121",
        "http://example.com:3121",
        "http://localhost:3121/library",
        "http://localhost:3121?next=/",
        "http://user:pass@localhost:3121",
        "ftp://localhost:3121",
        "http://localhost:notaport",
    ],
)
def test_validate_app_origin_refuses_non_localhost_or_malformed(bad_origin: str) -> None:
    """Refuse non-localhost or malformed origins fail-closed."""
    with pytest.raises(ValueError):
        validate_app_origin(bad_origin)


def test_validate_public_site_refuses_missing_storefront(tmp_path: Path) -> None:
    """Refuse startup when built public catalogue pages are absent."""
    with pytest.raises(RuntimeError, match="missing"):
        validate_public_site(tmp_path)


def test_leftover_state_file_is_refused_without_overwriting(tmp_path: Path) -> None:
    """Refuse an existing state file with exit code 2 while preserving sentinel bytes."""
    state_file = tmp_path / "c4-state.json"
    sentinel = "leftover-c4-sentinel\n"
    state_file.write_text(sentinel, encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            str(LAUNCHER),
            "--state",
            str(state_file),
            "--port",
            str(_free_port()),
            "--app-origin",
            "http://localhost:3121",
        ],
        capture_output=True,
        text=True,
        env=_subprocess_env(),
        check=False,
        timeout=120,
    )
    assert result.returncode == 2
    assert str(state_file) in result.stderr
    assert state_file.read_text(encoding="utf-8") == sentinel


def test_invalid_app_origin_exits_with_clear_refusal(tmp_path: Path) -> None:
    """Exit with code 2 when --app-origin is not a valid localhost origin."""
    state_file = tmp_path / "c4-bad-origin.json"
    result = subprocess.run(
        [
            sys.executable,
            str(LAUNCHER),
            "--state",
            str(state_file),
            "--port",
            str(_free_port()),
            "--app-origin",
            "https://evil.example",
        ],
        capture_output=True,
        text=True,
        env=_subprocess_env(),
        check=False,
        timeout=120,
    )
    assert result.returncode == 2
    assert "--app-origin" in result.stderr
    assert not state_file.exists()


def test_configure_runtime_environment_strips_external_and_shared_store_vars(
    tmp_path: Path,
) -> None:
    """Strip telemetry, breach-screening, provider, object-store and Redis vars before C4 starts."""
    env: dict[str, str] = {"PATH": "/usr/bin", **_POISONED_EXTERNAL_ENV}
    paths = configure_runtime_environment(
        temp_dir=tmp_path,
        app_origin="http://localhost:3121",
        cors_origins="http://localhost:3121,http://127.0.0.1:3121",
        polar_base_url="http://127.0.0.1:19999",
        polar_access_token="polar_c4_ephemeral",
        polar_webhook_secret="whsec_c4_ephemeral",
        env=env,
    )

    assert env["PATH"] == "/usr/bin"
    assert env["FLUCTARA_COMMERCE_ASSET_ROOT"] == str(paths["asset_root"])
    assert env["POLAR_ACCESS_TOKEN"] == "polar_c4_ephemeral"
    assert env["FLUCTARA_MAIL_TRANSPORT"] == "sink"
    for key in _POISONED_EXTERNAL_ENV:
        assert key not in env

    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import json, os; from pathlib import Path; "
                "from tests.e2e.serve_purchase_to_download_runtime import "
                "configure_runtime_environment; "
                "from fluctara.config import load_config; "
                f"configure_runtime_environment(temp_dir=Path({str(tmp_path)!r}), "
                "app_origin='http://localhost:3121', "
                "cors_origins='http://localhost:3121,http://127.0.0.1:3121', "
                "polar_base_url='http://127.0.0.1:19999', "
                "polar_access_token='polar_c4_ephemeral', "
                "polar_webhook_secret='whsec_c4_ephemeral'); "
                "cfg = load_config(); "
                "print(json.dumps({'sentry_dsn': cfg.sentry_dsn, "
                "'otel_endpoint': cfg.otel_endpoint, 'hibp_enabled': cfg.hibp_enabled, "
                "'redis_url': cfg.redis_url, "
                "'remaining': sorted(k for k in os.environ if k in "
                f"{sorted(_POISONED_EXTERNAL_ENV)!r})}}))"
            ),
        ],
        cwd=str(REPO_ROOT),
        env={**_subprocess_env(), **_POISONED_EXTERNAL_ENV},
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    observed = json.loads(probe.stdout)
    assert observed == {
        "sentry_dsn": None,
        "otel_endpoint": None,
        "hibp_enabled": False,
        "redis_url": None,
        "remaining": [],
    }


def test_runtime_boots_seeds_catalogue_sandbox_and_cleans_up_on_sigterm(tmp_path: Path) -> None:
    """Start the real C4 runtime with poisoned external vars, verify seeding and clean teardown."""
    port = _free_port()
    state_file = tmp_path / "c4-live-state.json"
    proc = subprocess.Popen(
        [
            sys.executable,
            str(LAUNCHER),
            "--state",
            str(state_file),
            "--port",
            str(port),
            "--app-origin",
            "http://localhost:3121",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**_subprocess_env(), **_POISONED_EXTERNAL_ENV},
    )
    temp_store_dir: Path | None = None
    try:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stdout, stderr = proc.communicate(timeout=120)
                raise AssertionError(
                    f"C4 runtime exited early ({proc.returncode}): "
                    f"stdout={stdout!r} stderr={stderr!r}"
                )
            if state_file.exists() and state_file.stat().st_size > 0:
                try:
                    health = httpx.get(f"http://127.0.0.1:{port}/health", timeout=120)
                    if health.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
            time.sleep(0.15)
        else:
            raise AssertionError("Timed out waiting for Chain C4 runtime /health")

        mode = stat.S_IMODE(state_file.stat().st_mode)
        assert mode == 0o600

        state = json.loads(state_file.read_text(encoding="utf-8"))
        assert state["merchant_id"] == MERCHANT_ID
        assert state["programme_id"] == PROGRAMME_ID
        assert state["sku_id"] == SKU_ID
        assert state["asset_id"] == ASSET_ID
        assert state["currency"] == OFFER_CURRENCY
        assert state["unit_amount_minor"] == OFFER_UNIT_AMOUNT_MINOR
        assert state["polar_webhook_secret"].startswith("whsec_")

        asset_path = Path(state["asset_path"])
        assert asset_path.is_file()
        raw_asset = asset_path.read_bytes()
        assert len(raw_asset) == state["asset_byte_length"]
        assert hashlib.sha256(raw_asset).hexdigest() == state["asset_sha256"]
        assert raw_asset[:4] == b"RIFF"

        temp_store_dir = Path(state["stores"]["runtime_db"]).parent
        assert temp_store_dir.is_dir()

        # Public storefront page is served read-only on loopback.
        offer_html = httpx.get(
            f"{state['public_site_url']}/programmes/instant-calm/",
            timeout=120,
        )
        assert offer_html.status_code == 200
        assert 'name="sku_id" value="instant-calm-audio"' in offer_html.text

        # Live catalogue projection matches the seeded Instant Calm deliverable.
        cat = httpx.get(
            f"{state['api_url']}/api/v1/catalogue?locale=en-GB&currency=EUR",
            timeout=120,
        )
        assert cat.status_code == 200
        payload = cat.json()
        assert len(payload["products"]) == 1
        product = payload["products"][0]
        assert product["programme_id"] == PROGRAMME_ID
        assert product["availability"] == "available"
        assert product["price"]["unit_amount_minor"] == OFFER_UNIT_AMOUNT_MINOR
        assert product["assets"][0]["artifact_sha256"] == state["asset_sha256"]

        # Billing runs in Polar mode rather than demo mode when queried authenticated.
        with httpx.Client(base_url=state["api_url"], timeout=120) as client:
            login = client.post(
                "/api/v1/auth/login",
                json={
                    "email": state["buyer"]["email"],
                    "password": state["buyer"]["password"],
                },
            )
            assert login.status_code == 200
            token = login.json()["token"]
            billing_mode = client.get(
                "/api/v1/billing/mode",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert billing_mode.status_code == 200
            assert billing_mode.json()["provider"] == "polar"
            assert billing_mode.json()["live"] is True

        # Zero orders, entitlements, deliveries or replay markers are pre-seeded.
        with closing(sqlite3.connect(state["stores"]["runtime_db"])) as conn, conn:
            for table, query in (
                ("commerce_orders", "SELECT COUNT(*) FROM commerce_orders"),
                ("commerce_checkouts", "SELECT COUNT(*) FROM commerce_checkouts"),
                ("commerce_entitlements", "SELECT COUNT(*) FROM commerce_entitlements"),
                ("commerce_download_grants", "SELECT COUNT(*) FROM commerce_download_grants"),
                ("commerce_deliveries", "SELECT COUNT(*) FROM commerce_deliveries"),
                ("commerce_provider_events", "SELECT COUNT(*) FROM commerce_provider_events"),
            ):
                count = conn.execute(query).fetchone()[0]
                assert count == 0, f"Expected clean baseline for {table}, got {count}"
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
        # Reading to the end also closes the runtime's output pipes.
        proc.communicate(timeout=120)

    assert proc.returncode == 0
    assert not state_file.exists()
    assert temp_store_dir is not None
    assert not temp_store_dir.exists()
