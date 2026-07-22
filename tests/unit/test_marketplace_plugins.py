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
    eng = PluginMarketplace()
    dev = eng.register_developer("Dev Co", "dev@co.com", "dev.co")
    assert dev is not None


def test_publish_plugin() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("Dev", "d@d.com", "dev")
    plugin = eng.publish_plugin(dev.developer_id, "My Plugin", "A plugin", "1.0.0")
    assert plugin is not None


def test_search_plugins() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("Dev", "d@d.com", "dev")
    eng.publish_plugin(dev.developer_id, "Alpha", "First", "1.0.0")
    results = eng.search_plugins("Alpha")
    assert len(results) >= 1
