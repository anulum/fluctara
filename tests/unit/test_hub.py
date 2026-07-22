# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hub
"""Unit surface of the persistent ``IntegrationHub`` suite.

Runs on the mixin's in-memory backend (``db=None``); the DB backend and
restart survival are pinned in ``tests/integration/test_hub_persistence.py``.
Covers the partner/webhook lifecycle, the digest-indexed API-key validation
(including the inactive-partner and dangling-index folds) and the documented
crash-window behaviour of the webhook roster.
"""

from __future__ import annotations

from fluctara.hub.integrations import IntegrationHub, _api_key_ref
from tests.unit._optional import must


def test_register_partner() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("Acme", tier="basic", contact_email="a@a.com")
    assert p.partner_id
    assert p.tier == "basic"
    assert p.rate_limit == 1000
    assert p.api_key.startswith("fluc_")


def test_get_partner() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("X")
    result = eng.get_partner(p.partner_id)
    assert result is not None
    assert result["name"] == "X"
    assert eng.get_partner("nonexistent") is None


def test_list_partners() -> None:
    eng = IntegrationHub()
    eng.register_partner("A")
    eng.register_partner("B")
    assert len(eng.list_partners()) == 2


def test_update_partner_tier() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("X", tier="sandbox")
    updated = eng.update_partner_tier(p.partner_id, "enterprise")
    assert updated is not None
    assert updated.tier == "enterprise"
    assert updated.rate_limit == 100000
    assert eng.update_partner_tier("nonexistent", "basic") is None


def test_validate_api_key() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("X")
    result = eng.validate_api_key(p.api_key)
    assert result is not None
    assert result.partner_id == p.partner_id
    assert eng.validate_api_key("invalid_key") is None


def test_validate_api_key_rejects_an_inactive_partner() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("X")
    eng._mutate("partner", p.partner_id, lambda r: {**r, "active": False})
    assert eng.validate_api_key(p.api_key) is None


def test_validate_api_key_with_a_dangling_index_returns_none() -> None:
    # The key index survives but the partner row is gone — folds to None.
    eng = IntegrationHub()
    p = eng.register_partner("X")
    eng._delete("partner", p.partner_id)
    assert eng.validate_api_key(p.api_key) is None


def test_api_key_index_stores_the_digest_not_the_key() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("X")
    ref = _api_key_ref(p.api_key)
    assert len(ref) == 64 and ref != p.api_key
    loaded = eng._load("api_key", ref)
    assert loaded == {"partner_id": p.partner_id}
    assert eng._load("api_key", p.api_key) is None


def test_create_webhook() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("X")
    wh = eng.create_webhook(
        p.partner_id,
        "https://example.com/hook",
        ["session.start", "session.end"],
    )
    assert wh is not None
    assert wh.webhook_id
    assert len(wh.events) == 2
    assert wh.secret
    assert eng.create_webhook("nonexistent", "url", []) is None


def test_list_webhooks() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("X")
    eng.create_webhook(p.partner_id, "https://a.com/h", ["session.start"])
    eng.create_webhook(p.partner_id, "https://b.com/h", ["session.end"])
    hooks = eng.list_webhooks(p.partner_id)
    assert len(hooks) == 2


def test_delete_webhook() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("X")
    wh = eng.create_webhook(p.partner_id, "https://a.com/h", ["session.start"])
    assert eng.delete_webhook(must(wh).webhook_id) is True
    assert eng.delete_webhook("nonexistent") is False
    assert len(eng.list_webhooks(p.partner_id)) == 0


def test_delete_webhook_removes_it_from_the_partner_roster() -> None:
    eng = IntegrationHub()
    p = eng.register_partner("X")
    kept = eng.create_webhook(p.partner_id, "https://a.com/h", [])
    gone = eng.create_webhook(p.partner_id, "https://b.com/h", [])
    assert eng.delete_webhook(must(gone).webhook_id) is True
    partner = eng.get_partner(p.partner_id)
    assert partner is not None
    assert partner["webhooks"] == [must(kept).webhook_id]


def test_list_webhooks_skips_a_dangling_roster_entry() -> None:
    # Crash window: the roster append landed but the webhook write did not.
    eng = IntegrationHub()
    p = eng.register_partner("X")
    wh = eng.create_webhook(p.partner_id, "https://a.com/h", [])
    eng._delete("webhook", must(wh).webhook_id)
    assert eng.list_webhooks(p.partner_id) == []
    # delete_webhook on the dangling id reports False (no webhook entity).
    assert eng.delete_webhook(must(wh).webhook_id) is False


def test_delete_webhook_tolerates_an_already_reconciled_roster() -> None:
    # The roster lost the id (reconciled elsewhere) — delete still succeeds.
    eng = IntegrationHub()
    p = eng.register_partner("X")
    wh = eng.create_webhook(p.partner_id, "https://a.com/h", [])
    eng._mutate("partner", p.partner_id, lambda r: {**r, "webhooks": []})
    assert eng.delete_webhook(must(wh).webhook_id) is True
    assert eng.list_webhooks(p.partner_id) == []


def test_list_templates() -> None:
    eng = IntegrationHub()
    templates = eng.list_templates()
    assert len(templates) == 4
    clinical = eng.list_templates(category="clinical")
    assert len(clinical) == 1


def test_get_template() -> None:
    eng = IntegrationHub()
    result = eng.get_template("tpl-sleep-tracker")
    assert result is not None
    assert result["category"] == "health"
    assert eng.get_template("nonexistent") is None


def test_tier_rate_limits() -> None:
    eng = IntegrationHub()
    for tier, expected_limit in [
        ("sandbox", 100),
        ("professional", 10000),
        ("strategic", 1000000),
    ]:
        p = eng.register_partner(f"P-{tier}", tier=tier)
        assert p.rate_limit == expected_limit
