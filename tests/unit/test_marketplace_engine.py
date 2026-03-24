# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.marketplace.engine import MarketplaceEngine


def test_register_developer():
    eng = MarketplaceEngine()
    dev = eng.register_developer("Dev Co", "dev@co.com", "dev.co")
    assert dev is not None


def test_publish_plugin():
    eng = MarketplaceEngine()
    dev = eng.register_developer("Dev", "d@d.com", "dev")
    plugin = eng.publish_plugin(dev.developer_id, "My Plugin", "A plugin", "1.0.0")
    assert plugin is not None


def test_search_plugins():
    eng = MarketplaceEngine()
    dev = eng.register_developer("Dev", "d@d.com", "dev")
    eng.publish_plugin(dev.developer_id, "Alpha", "First", "1.0.0")
    results = eng.search_plugins("Alpha")
    assert len(results) >= 1
