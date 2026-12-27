# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for the C1 account-lifecycle disposable runtime
"""Verify fail-closed leftover-state refusal, seeding and clean teardown."""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from tests.e2e.disposable_runtime import ISOLATED_ENV_PREFIXES, isolate_runtime_environment
from tests.e2e.serve_account_lifecycle_runtime import (
    configure_runtime_environment,
    validate_app_origin,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "tests" / "e2e" / "serve_account_lifecycle_runtime.py"
_POISONED_EXTERNAL_ENV: dict[str, str] = {
    "FLUCTARA_SENTRY_DSN": "https://test@127.0.0.1:1/1",
    "FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:1/v1/traces",
    "FLUCTARA_HIBP_ENABLED": "true",
    "FLUCTARA_HIBP_RANGE_URL": "http://127.0.0.1:1/range",
    "FLUCTARA_REDIS_URL": "redis://127.0.0.1:1/0",
    "FLUCTARA_COMMERCE_OBJECT_ENDPOINT": "http://127.0.0.1:1/objects",
    "FLUCTARA_BABYLON_COSMIC_URL": "http://127.0.0.1:1/cosmic",
    "FLUCTARA_TERRA_API_KEY": "terra-fluctara-should-not-leak",
    "POLAR_ACCESS_TOKEN": "polar-should-not-leak",
    "STRIPE_SECRET_KEY": "sk-test-should-not-leak",
    "TERRA_API_KEY": "terra-should-not-leak",
    "EMOTIV_CLIENT_SECRET": "emotiv-should-not-leak",
}


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    src_path = str(_REPO_ROOT / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_path}:{existing}" if existing else src_path
    return env


def test_validate_app_origin_accepts_localhost_and_adds_loopback_cors() -> None:
    """Accept canonical localhost origins and add loopback IP CORS entries."""
    origin, cors = validate_app_origin("http://localhost:3118/")
    assert origin == "http://localhost:3118"
    assert cors == "http://localhost:3118,http://127.0.0.1:3118"

    origin_no_port, cors_no_port = validate_app_origin("https://localhost")
    assert origin_no_port == "https://localhost"
    assert cors_no_port == "https://localhost,https://127.0.0.1"


@pytest.mark.parametrize(
    "bad_origin",
    [
        "http://127.0.0.1:3118",
        "http://example.com:3118",
        "http://localhost:3118/login",
        "http://localhost:3118?next=/",
        "http://user:pass@localhost:3118",
        "ftp://localhost:3118",
        "http://localhost:notaport",
    ],
)
def test_validate_app_origin_refuses_non_localhost_or_malformed(bad_origin: str) -> None:
    """Refuse malformed, non-localhost, path-bearing or credentialed origins."""
    with pytest.raises(ValueError):
        validate_app_origin(bad_origin)


def test_leftover_state_file_is_refused_without_overwriting(tmp_path: Path) -> None:
    """Fail closed with exit code 2 without modifying a pre-existing state file."""
    state_path = tmp_path / "account-lifecycle-state.json"
    sentinel = '{"leftover": true}\n'
    state_path.write_text(sentinel, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(_SCRIPT), "--state", str(state_path), "--port", "0"],
        cwd=str(_REPO_ROOT),
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert result.returncode == 2
    assert "state file already exists" in result.stderr
    assert str(state_path) in result.stderr
    assert state_path.read_text(encoding="utf-8") == sentinel


def test_invalid_app_origin_exits_with_clear_refusal(tmp_path: Path) -> None:
    """Exit with code 2 and leave no state file when --app-origin is invalid."""
    state_path = tmp_path / "unused-state.json"

    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "--state",
            str(state_path),
            "--port",
            "0",
            "--app-origin",
            "http://127.0.0.1:3118",
        ],
        cwd=str(_REPO_ROOT),
        env=_subprocess_env(),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert result.returncode == 2
    assert "localhost origin" in result.stderr
    assert not state_path.exists()


def test_isolate_runtime_environment_strips_all_known_prefixes() -> None:
    """Drop every inherited FLUCTARA_/POLAR_/STRIPE_/TERRA_/EMOTIV_ key before overrides."""
    env: dict[str, str] = {
        "PATH": "/usr/bin",
        "UNRELATED_KEEP": "keep-me",
        **_POISONED_EXTERNAL_ENV,
        "FLUCTARA_AUTH_SECRET": "inherited-secret",
    }

    removed = isolate_runtime_environment(env, {"FLUCTARA_AUTH_SECRET": "fresh-secret"})

    assert ISOLATED_ENV_PREFIXES == ("FLUCTARA_", "POLAR_", "STRIPE_", "TERRA_", "EMOTIV_")
    assert env["PATH"] == "/usr/bin"
    assert env["UNRELATED_KEEP"] == "keep-me"
    assert env["FLUCTARA_AUTH_SECRET"] == "fresh-secret"
    for key in _POISONED_EXTERNAL_ENV:
        assert key not in env
        assert key in removed
    assert "FLUCTARA_AUTH_SECRET" not in removed


def test_configure_runtime_environment_strips_external_and_shared_store_vars(
    tmp_path: Path,
) -> None:
    """Strip telemetry, breach-screening, provider and Redis vars before C1 starts."""
    env: dict[str, str] = {"PATH": "/usr/bin", **_POISONED_EXTERNAL_ENV}
    stores = configure_runtime_environment(
        tmp_path,
        auth_secret="ephemeral-c1-secret",
        app_origin="http://localhost:3118",
        cors_origins="http://localhost:3118,http://127.0.0.1:3118",
        env=env,
    )

    assert env["PATH"] == "/usr/bin"
    assert env["FLUCTARA_AUTH_DB_PATH"] == stores["auth_db"]
    assert env["FLUCTARA_MAIL_TRANSPORT"] == "sink"
    for key in _POISONED_EXTERNAL_ENV:
        assert key not in env

    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import json, os; from pathlib import Path; "
                "from tests.e2e.serve_account_lifecycle_runtime import "
                "configure_runtime_environment; "
                "from fluctara.config import load_config; "
                f"configure_runtime_environment(Path({str(tmp_path)!r}), "
                "auth_secret='probe-secret', "
                "app_origin='http://localhost:3118', "
                "cors_origins='http://localhost:3118,http://127.0.0.1:3118'); "
                "cfg = load_config(); "
                "print(json.dumps({'sentry_dsn': cfg.sentry_dsn, "
                "'otel_endpoint': cfg.otel_endpoint, 'hibp_enabled': cfg.hibp_enabled, "
                "'redis_url': cfg.redis_url, "
                "'remaining': sorted(k for k in os.environ if k in "
                f"{sorted(_POISONED_EXTERNAL_ENV)!r})}}))"
            ),
        ],
        cwd=str(_REPO_ROOT),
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


def test_runtime_starts_seeds_real_stores_and_cleans_up_on_sigterm(tmp_path: Path) -> None:
    """Verify real multi-store seeding, poisoned-env isolation, /health and SIGTERM cleanup."""
    state_path = tmp_path / "account-lifecycle-state.json"
    proc = subprocess.Popen(
        [sys.executable, str(_SCRIPT), "--state", str(state_path), "--port", "0"],
        cwd=str(_REPO_ROOT),
        env={**_subprocess_env(), **_POISONED_EXTERNAL_ENV},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 120
        payload: dict[str, object] | None = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stdout, stderr = proc.communicate(timeout=120)
                raise AssertionError(
                    f"Runtime exited prematurely ({proc.returncode}): {stdout} {stderr}"
                )
            if state_path.is_file() and state_path.stat().st_size > 0:
                try:
                    payload = json.loads(state_path.read_text(encoding="utf-8"))
                    break
                except json.JSONDecodeError:
                    pass
            time.sleep(0.05)
        assert payload is not None, "Timed out waiting for runtime state file"
        assert (state_path.stat().st_mode & 0o777) == 0o600

        api_url = str(payload["api_url"])
        health_deadline = time.monotonic() + 120.0
        healthy = False
        while time.monotonic() < health_deadline:
            try:
                response = httpx.get(f"{api_url}/health", timeout=120)
                if response.status_code == 200:
                    healthy = True
                    break
            except httpx.HTTPError:
                time.sleep(0.05)
        assert healthy, "Runtime /health did not respond 200"

        stores = payload["stores"]
        assert isinstance(stores, dict)
        auth_db = Path(str(stores["auth_db"]))
        runtime_db = Path(str(stores["runtime_db"]))
        rights_db = Path(str(stores["rights_db"]))
        mail_db = Path(str(stores["mail_db"]))
        temp_dir = auth_db.parent
        assert auth_db.is_file()
        assert runtime_db.is_file()
        assert rights_db.is_file()
        assert mail_db.is_file()

        operator = payload["operator"]
        bystander = payload["bystander"]
        assert isinstance(operator, dict)
        assert isinstance(bystander, dict)
        bystander_user = bystander["user"]
        operator_user = operator["user"]
        assert isinstance(bystander_user, dict)
        assert isinstance(operator_user, dict)
        assert operator_user["id"] != bystander_user["id"]

        with closing(sqlite3.connect(auth_db)) as conn, conn:
            emails = {row[0] for row in conn.execute("SELECT email FROM users").fetchall()}
            assert emails == {"c1-operator@fluctara.test", "c1-bystander@fluctara.test"}
        with closing(sqlite3.connect(runtime_db)) as conn, conn:
            profiles = conn.execute(
                "SELECT current_revision FROM body_profiles WHERE owner_id = ?",
                (str(bystander_user["id"]),),
            ).fetchall()
            assert profiles == [(1,)]
        with closing(sqlite3.connect(mail_db)) as conn, conn:
            prefs = conn.execute(
                "SELECT digest_enabled, preferred_locale FROM mail_preferences WHERE user_id = ?",
                (str(bystander_user["id"]),),
            ).fetchall()
            assert prefs == [(1, "en")]
        with closing(sqlite3.connect(rights_db)) as conn, conn:
            grants = conn.execute(
                "SELECT purpose_id, granted FROM rights_grants WHERE subject_id = ?",
                (str(bystander_user["id"]),),
            ).fetchall()
            assert grants == [("PUR-PERSONALISE", 1)]
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
            proc.communicate(timeout=120)

    assert proc.returncode == 0
    assert not state_path.exists()
    assert not temp_dir.exists()
