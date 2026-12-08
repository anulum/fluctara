# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Plugin Marketplace

from __future__ import annotations

from fluctara.marketplace.plugins import PluginMarketplace


def test_register_developer() -> None:
    """Public developer lookup retains the registered owner and display name."""
    eng = PluginMarketplace()
    dev = eng.register_developer("Dev Co", "dev@co.com")
    stored = eng.get_developer(dev.developer_id)
    assert stored is not None
    assert stored["developer_id"] == dev.developer_id
    assert stored["user_id"] == "Dev Co"
    assert stored["display_name"] == "dev@co.com"
    assert eng.list_developers() == [stored]


def test_publish_plugin() -> None:
    """Publishing stores the exact metadata, initial version and developer association."""
    eng = PluginMarketplace()
    dev = eng.register_developer("Dev", "d@d.com")
    plugin = eng.publish_plugin(dev.developer_id, "My Plugin", "A plugin", version="1.0.0")
    assert plugin is not None
    stored = eng.get_plugin(plugin.plugin_id)
    assert stored is not None
    assert stored["plugin_id"] == plugin.plugin_id
    assert stored["name"] == "My Plugin"
    assert stored["description"] == "A plugin"
    assert stored["developer_id"] == dev.developer_id
    assert stored["current_version"] == "1.0.0"
    assert stored["status"] == "published"
    assert eng.get_plugin_by_slug(plugin.slug) == stored
    developer = eng.get_developer(dev.developer_id)
    assert developer is not None
    assert developer["plugin_ids"] == [plugin.plugin_id]


def test_search_plugins() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("Dev", "d@d.com")
    eng.publish_plugin(dev.developer_id, "Alpha", "First", "1.0.0")
    results = eng.search_plugins("Alpha")
    assert len(results) >= 1
