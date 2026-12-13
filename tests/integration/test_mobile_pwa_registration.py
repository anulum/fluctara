# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile registration and offline resources
"""Exercise signed compatibility requests and read their effects via the native mobile API."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token, get_auth_secret

_PWA = "/api/v3/mobile-pwa"
_REGISTER = f"{_PWA}/register-device"
_NATIVE = "/api/v1/mobile/device"


def _headers() -> dict[str, str]:
    """Sign a distinct account for this exercise."""
    return {"Authorization": f"Bearer {create_token(uuid4().hex, get_auth_secret())}"}


def test_registration_is_owned_and_repeatable(client: TestClient) -> None:
    """Rotate and remove a token without duplicating devices or changing a peer's record."""
    alice, bob = _headers(), _headers()
    device = {"device_id": "shared", "platform": "web"}
    first = client.post(_REGISTER, headers=alice, json={**device, "push_token": "alpha"}).json()
    assert first["push_token_registered"] and "alpha" not in str(first)
    records = client.get(f"{_NATIVE}/user", headers=alice).json()["devices"]
    assert len(records) == 1 and records[0]["push_token"] == "alpha"
    key = records[0]["device_id"]
    assert first["registration_id"] == key and first["device_id"] == "shared"
    other = client.post(_REGISTER, headers=bob, json={**device, "push_token": "beta"}).json()
    assert other["registration_id"] != key
    assert (
        client.patch(
            f"{_NATIVE}/{key}/push-token", headers=bob, json={"push_token": "other"}
        ).status_code
        == 404
    )
    again = client.post(_REGISTER, headers=alice, json={**device, "push_token": "gamma"}).json()
    assert again["registration_id"] == key
    updated = client.get(f"{_NATIVE}/user", headers=alice).json()["devices"]
    assert len(updated) == 1 and updated[0]["push_token"] == "gamma"
    assert updated[0]["registered_at"] == records[0]["registered_at"]
    cleared = client.post(_REGISTER, headers=alice, json=device).json()
    assert not cleared["push_token_registered"]
    assert client.get(f"{_NATIVE}/user", headers=alice).json()["devices"][0]["push_token"] == ""
    assert client.get(f"{_NATIVE}/user", headers=bob).json()["devices"][0]["push_token"] == "beta"


def test_concurrent_registration(client: TestClient) -> None:
    """Independent HTTP connections converge on a single native record for the same device."""
    headers = _headers()

    def submit(_: int) -> str:
        """Retry one registration and read the native identifier."""
        result = client.post(
            _REGISTER, headers=headers, json={"device_id": "phone", "platform": "ios"}
        )
        assert result.status_code == 200
        return str(result.json()["registration_id"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        keys = set(pool.map(submit, range(4)))
    devices = client.get(f"{_NATIVE}/user", headers=headers).json()["devices"]
    assert len(devices) == 1 and keys == {devices[0]["device_id"]}


@pytest.mark.parametrize(
    "bad",
    [
        {"device_id": "  "},
        {"platform": "unknown"},
        {"push_token": " "},
        {"device_id": "x" * 257},
        {"push_token": "x" * 4097},
        {"user_id": "other"},
    ],
)
def test_invalid_registration(client: TestClient, bad: dict[str, str]) -> None:
    """Refuse invalid input before persisting any record."""
    headers = _headers()
    result = client.post(
        _REGISTER, headers=headers, json={"device_id": "watch", "platform": "android", **bad}
    )
    assert result.status_code == 422
    assert client.get(f"{_NATIVE}/user", headers=headers).json()["devices"] == []


def test_manifest_and_shell(client: TestClient) -> None:
    """Resolve every icon and entry point and compare the installed assets to the API."""
    manifest = client.get(f"{_PWA}/manifest.json").json()
    for icon in manifest["icons"]:
        response = client.get(icon["src"])
        assert response.status_code == 200 and response.headers["content-type"].startswith(
            icon["type"]
        )
    base = "/static/mobile"
    assert manifest == client.get(f"{base}/manifest.webmanifest").json()
    assert manifest["start_url"] == f"{base}/index.html"
    assert client.get(manifest["start_url"]).status_code == 200
    worker = client.get(f"{_PWA}/service-worker.js")
    assert worker.headers["service-worker-allowed"] == manifest["scope"] == f"{base}/"
    assert worker.content == client.get(f"{base}/worker.js").content
    assert client.get(f"{_PWA}/quick-session").json() == client.get(f"{base}/presets.json").json()
    assert client.get(f"{_PWA}/config").json()["features"]["offline_mode"]
    health = client.get(f"{_PWA}/health").json()
    assert datetime.fromtimestamp(health["timestamp"], UTC).replace(
        microsecond=0
    ) == datetime.fromisoformat(health["server_time"])


def test_registration_cannot_reclaim_foreign_device(client: TestClient) -> None:
    """Keep the store's owner authoritative when the original device payload disagrees."""
    headers = _headers()
    device = {"device_id": "tablet", "platform": "android", "push_token": "before"}
    key = client.post(_REGISTER, headers=headers, json=device).json()["registration_id"]
    owner = uuid4().hex
    with get_session() as db:
        row = (
            db.query(GenericStore)
            .filter_by(engine="mobile", entity_type="device", entity_id=key)
            .one()
        )
        row.user_id = owner
        db.commit()
    denied = client.post(_REGISTER, headers=headers, json={**device, "push_token": "after"})
    assert denied.status_code == 404
    assert client.get(f"{_NATIVE}/user", headers=headers).json()["devices"] == []
    current = {"Authorization": f"Bearer {create_token(owner, get_auth_secret())}"}
    assert (
        client.get(f"{_NATIVE}/user", headers=current).json()["devices"][0]["push_token"]
        == "before"
    )
