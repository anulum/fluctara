# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scpn Knowledge
"""Tests for the SCPN knowledge store."""

from __future__ import annotations

from fluctara.scpn.knowledge import KnowledgeStore


def test_default_facts_count() -> None:
    store = KnowledgeStore()
    assert store.fact_count == 7


def test_retrieve_sky_color() -> None:
    store = KnowledgeStore()
    result = store.retrieve("What color is the sky?")
    assert result is not None
    assert "blue" in result


def test_retrieve_scpn_layers() -> None:
    store = KnowledgeStore()
    result = store.retrieve("How many SCPN layers?")
    assert result is not None
    assert "16" in result


def test_retrieve_no_match() -> None:
    store = KnowledgeStore()
    assert store.retrieve("xyzzy plugh") is None


def test_add_fact() -> None:
    store = KnowledgeStore()
    store.add_fact("test topic", "test answer")
    result = store.retrieve("about topic")
    assert result is not None
    assert "test answer" in result
    assert store.fact_count == 8


def test_custom_facts() -> None:
    store = KnowledgeStore({"custom key": "custom value"})
    assert store.fact_count == 1
    result = store.retrieve("query with key")
    assert result is not None
    assert "custom value" in result


def test_empty_store() -> None:
    store = KnowledgeStore({})
    assert store.fact_count == 0
    assert store.retrieve("anything") is None
