# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sdk Portal

from __future__ import annotations

from fluctara.sdk.portal import DeveloperPortal


def test_create_key() -> None:
    portal = DeveloperPortal()
    key, raw = portal.create_key("org1", "Test Key", environment="sandbox")
    assert key.org_id == "org1"
    assert key.name == "Test Key"
    assert key.environment == "sandbox"
    assert key.status == "active"
    assert raw.startswith("fl_sand_")
    assert key.prefix == raw[:8]


def test_list_keys() -> None:
    portal = DeveloperPortal()
    portal.create_key("org1", "Key A")
    portal.create_key("org1", "Key B")
    portal.create_key("org2", "Key C")
    assert len(portal.list_keys("org1")) == 2
    assert len(portal.list_keys("org2")) == 1


def test_revoke_key() -> None:
    portal = DeveloperPortal()
    key, _ = portal.create_key("org1", "Ephemeral")
    assert portal.revoke_key(key.key_id)
    assert len(portal.list_keys("org1")) == 0


def test_revoke_nonexistent() -> None:
    portal = DeveloperPortal()
    assert not portal.revoke_key("fake")


def test_validate_key() -> None:
    portal = DeveloperPortal()
    key, raw = portal.create_key("org1", "Valid")
    result = portal.validate_key(raw)
    assert result is not None
    assert result.key_id == key.key_id
    assert result.last_used_at is not None


def test_validate_revoked_key() -> None:
    portal = DeveloperPortal()
    key, raw = portal.create_key("org1", "Revokable")
    portal.revoke_key(key.key_id)
    assert portal.validate_key(raw) is None


def test_validate_bad_key() -> None:
    portal = DeveloperPortal()
    assert portal.validate_key("fl_fake_badkey") is None


def test_record_usage() -> None:
    portal = DeveloperPortal()
    rec = portal.record_usage("org1", "k1", "/api/v1/sessions", "GET", 200, 15.3)
    assert rec.org_id == "org1"
    assert rec.endpoint == "/api/v1/sessions"
    assert rec.latency_ms == 15.3


def test_usage_summary() -> None:
    portal = DeveloperPortal()
    for i in range(5):
        portal.record_usage("org1", "k1", "/api/v1/sessions", "GET", 200, 10.0 + i)
    portal.record_usage("org1", "k1", "/api/v1/protocols", "GET", 404, 5.0)

    summary = portal.get_usage_summary("org1")
    assert summary.total_requests == 6
    assert summary.success_count == 5
    assert summary.error_count == 1
    assert summary.avg_latency_ms > 0
    assert len(summary.top_endpoints) == 2


def test_list_docs() -> None:
    portal = DeveloperPortal()
    docs = portal.list_docs()
    assert len(docs) == 10
    assert docs[0]["slug"] == "getting-started"


def test_get_doc() -> None:
    portal = DeveloperPortal()
    doc = portal.get_doc("authentication")
    assert doc is not None
    assert doc["title"] == "Authentication"


def test_get_doc_not_found() -> None:
    portal = DeveloperPortal()
    assert portal.get_doc("nonexistent") is None


def test_sandbox_request() -> None:
    portal = DeveloperPortal()
    _, raw = portal.create_key("org1", "Sandbox", environment="sandbox")
    result = portal.sandbox_request(raw, "/api/v1/sessions")
    assert result["ok"] is True
    assert result["simulated"] is True


def test_sandbox_rejects_production_key() -> None:
    portal = DeveloperPortal()
    _, raw = portal.create_key("org1", "Prod", environment="production")
    result = portal.sandbox_request(raw, "/api/v1/sessions")
    assert result["ok"] is False
    assert result["error"] == "sandbox_key_required"


def test_sandbox_rejects_invalid_key() -> None:
    portal = DeveloperPortal()
    result = portal.sandbox_request("fl_fake_invalid", "/api/v1/test")
    assert result["ok"] is False
    assert result["error"] == "invalid_key"
