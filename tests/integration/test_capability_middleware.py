# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability policy operation integration tests
"""Exercise real render and listening entry points under reversible policy selection."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Keep billing, listening admissions and sealed render custody in isolated real databases."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_STREAM_CACHE_DIR", str(tmp_path / "stream-cache"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-capability-render-key")
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_MODE", "current")
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT", "2026-01-01T00:00:00Z")
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as value:
        value.headers["Authorization"] = (
            f"Bearer {create_token('operation-listener', _AUTH_SECRET)}"
        )
        yield value


@pytest.mark.parametrize(
    "generator",
    [
        "binaural",
        "isochronic",
        "noise",
        "chaos",
        "binaural/chaos",
        "isochronic/chaos",
    ],
)
def test_real_studio_generators_share_operation_policy(client: TestClient, generator: str) -> None:
    """All six native Studio endpoints retain raw rendering without a new paywall."""
    response = client.post(
        "/api/v1/audio/" + generator,
        json={"duration_s": 0.1},
        headers={"Idempotency-Key": "policy-" + generator.replace("/", "-")},
    )
    assert response.status_code == 200, response.text[:100]
    assert response.headers["x-capability-policy"] == "current-rights.v1"
    assert response.headers["x-capability-id"] == "studio.generator.render"
    assert response.content[:4] == b"RIFF"
    assert response.content[8:12] == b"WAVE"
    assert len(response.content) > 44


def test_policy_does_not_bypass_listening_duration_or_consumption(client: TestClient) -> None:
    """Policy allowance still reaches the real transactional admission owner."""
    path = "/api/v1/membership/listening/admissions"
    excessive = client.post(
        path + "?tier=ENTERPRISE",
        json={
            "intent_id": "too-long",
            "source_key": "plan:focus",
            "duration_s": 1201,
        },
    )
    assert (excessive.status_code, excessive.json()) == (
        409,
        {"detail": "Session duration exceeds the plan limit"},
    )
    for index in range(3):
        response = client.post(
            path,
            json={
                "intent_id": f"start-{index}",
                "source_key": "plan:focus",
                "duration_s": 60,
            },
        )
        assert response.status_code == 200
        assert response.headers["x-capability-id"] == "listening.local.start"
        admission = response.json()["admission_id"]
        assert client.post(path + f"/{admission}/started").status_code == 200
    exhausted = client.post(
        path,
        json={
            "intent_id": "exhausted",
            "source_key": "plan:focus",
            "duration_s": 60,
        },
    )
    assert (exhausted.status_code, exhausted.json()) == (
        409,
        {"detail": "Weekly Free session allowance exhausted"},
    )
    reused = client.post(
        path,
        json={"intent_id": "start-0", "source_key": "plan:calm", "duration_s": 60},
    )
    assert (reused.status_code, reused.json()) == (
        409,
        {"detail": "Listening intent already belongs to another attempt"},
    )


def test_bad_rollout_blocks_mapped_operations_and_rollback_restores_them(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bad setting does not affect independent account/catalogue access."""
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_MODE", "invalid")
    render = {"Idempotency-Key": "rollout-binaural"}
    response = client.post("/api/v1/audio/binaural", json={"duration_s": 0.1}, headers=render)
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/api/v1/membership/access").status_code == 200
    assert client.post("/api/v1/audio/binaural-other", json={}).status_code == 404
    monkeypatch.setenv("FLUCTARA_CAPABILITY_POLICY_MODE", "baseline")
    restored = client.post("/api/v1/audio/binaural", json={"duration_s": 0.1}, headers=render)
    assert restored.status_code == 200
    assert restored.headers["x-capability-policy"] == "legacy-rights.v1"


def test_runtime_request_validation_and_authentication_remain_required(client: TestClient) -> None:
    """An allowed operation cannot bypass actual request and caller validation."""
    response = client.post("/api/v1/audio/binaural", json={"sample_rate": 3})
    assert response.status_code == 422
    client.headers.pop("Authorization")
    assert client.post("/api/v1/audio/binaural", json={"duration_s": 0.1}).status_code == 401


@pytest.mark.parametrize(
    "capability,status", [("new-unregistered-operation", 403), ("purchase.programme.download", 503)]
)
def test_new_route_bindings_cannot_inherit_legacy_default_allow(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, capability: str, status: int
) -> None:
    """An invalid new binding is refused before the existing real renderer executes."""
    from fluctara.middleware import capability_policy

    monkeypatch.setattr(
        capability_policy,
        "OPERATION_ROUTES",
        {
            ("POST", "/api/v1/audio/binaural"): capability,
        },
    )
    response = client.post("/api/v1/audio/binaural", json={"duration_s": 0.1})
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert not response.content.startswith(b"RIFF")


def test_stream_binding_keeps_idempotent_admission_and_real_audio(client: TestClient) -> None:
    """The signed stream alias reaches the same operation policy and durable ledger."""
    prepared = client.post(
        "/api/v1/stream/tokens",
        json={
            "protocol_id": "power_nap",
            "duration_s": 1,
        },
    )
    assert prepared.status_code == 200
    body = {"token": prepared.json()["token"], "intent_id": "stream-policy"}
    activation = client.post("/api/v1/stream/activate", json=body)
    assert activation.status_code == 200
    assert activation.headers["x-capability-id"] == "listening.stream.start"
    assert activation.headers["x-capability-policy"] == "current-rights.v1"
    value = activation.json()
    repeat = client.post("/api/v1/stream/activate", json=body)
    assert repeat.json()["admission_id"] == value["admission_id"]
    listening = "/api/v1/membership/listening"
    assert client.get(listening).json()["usage"]["used"] == 1
    audio = client.get(value["url"], headers={"Range": "bytes=0-99"})
    assert audio.status_code == 206
    assert audio.content.startswith(b"RIFF")
    cancelled = client.post(listening + "/admissions/" + value["admission_id"] + "/cancel")
    assert cancelled.json()["cancelled"] is True
    assert client.get(listening).json()["usage"]["used"] == 0
    assert client.get(value["url"]).status_code == 403
