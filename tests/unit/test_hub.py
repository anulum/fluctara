# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hub

from __future__ import annotations

from fluctara.hub.integrations import IntegrationHub


def test_register_partner():
    eng = IntegrationHub()
    p = eng.register_partner("Acme", tier="basic", contact_email="a@a.com")
    assert p.partner_id
    assert p.tier == "basic"
    assert p.rate_limit == 1000
    assert p.api_key.startswith("fluc_")


def test_get_partner():
    eng = IntegrationHub()
    p = eng.register_partner("X")
    result = eng.get_partner(p.partner_id)
    assert result is not None
    assert result["name"] == "X"
    assert eng.get_partner("nonexistent") is None


def test_list_partners():
    eng = IntegrationHub()
    eng.register_partner("A")
    eng.register_partner("B")
    assert len(eng.list_partners()) == 2


def test_update_partner_tier():
    eng = IntegrationHub()
    p = eng.register_partner("X", tier="sandbox")
    updated = eng.update_partner_tier(p.partner_id, "enterprise")
    assert updated is not None
    assert updated.tier == "enterprise"
    assert updated.rate_limit == 100000
    assert eng.update_partner_tier("nonexistent", "basic") is None


def test_validate_api_key():
    eng = IntegrationHub()
    p = eng.register_partner("X")
    result = eng.validate_api_key(p.api_key)
    assert result is not None
    assert result.partner_id == p.partner_id
    assert eng.validate_api_key("invalid_key") is None


def test_create_webhook():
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


def test_list_webhooks():
    eng = IntegrationHub()
    p = eng.register_partner("X")
    eng.create_webhook(p.partner_id, "https://a.com/h", ["session.start"])
    eng.create_webhook(p.partner_id, "https://b.com/h", ["session.end"])
    hooks = eng.list_webhooks(p.partner_id)
    assert len(hooks) == 2


def test_delete_webhook():
    eng = IntegrationHub()
    p = eng.register_partner("X")
    wh = eng.create_webhook(p.partner_id, "https://a.com/h", ["session.start"])
    assert eng.delete_webhook(wh.webhook_id) is True
    assert eng.delete_webhook("nonexistent") is False
    assert len(eng.list_webhooks(p.partner_id)) == 0


def test_list_templates():
    eng = IntegrationHub()
    templates = eng.list_templates()
    assert len(templates) == 4
    clinical = eng.list_templates(category="clinical")
    assert len(clinical) == 1


def test_get_template():
    eng = IntegrationHub()
    result = eng.get_template("tpl-sleep-tracker")
    assert result is not None
    assert result["category"] == "health"
    assert eng.get_template("nonexistent") is None


def test_tier_rate_limits():
    eng = IntegrationHub()
    for tier, expected_limit in [
        ("sandbox", 100),
        ("professional", 10000),
        ("strategic", 1000000),
    ]:
        p = eng.register_partner(f"P-{tier}", tier=tier)
        assert p.rate_limit == expected_limit
