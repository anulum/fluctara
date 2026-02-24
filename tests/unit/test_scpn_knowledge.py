# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for the SCPN knowledge store."""

from __future__ import annotations

from fluctara.scpn.knowledge import KnowledgeStore


def test_default_facts_count():
    store = KnowledgeStore()
    assert store.fact_count == 7


def test_retrieve_sky_color():
    store = KnowledgeStore()
    result = store.retrieve("What color is the sky?")
    assert result is not None
    assert "blue" in result


def test_retrieve_scpn_layers():
    store = KnowledgeStore()
    result = store.retrieve("How many SCPN layers?")
    assert result is not None
    assert "16" in result


def test_retrieve_no_match():
    store = KnowledgeStore()
    assert store.retrieve("xyzzy plugh") is None


def test_add_fact():
    store = KnowledgeStore()
    store.add_fact("test topic", "test answer")
    result = store.retrieve("about topic")
    assert result is not None
    assert "test answer" in result
    assert store.fact_count == 8


def test_custom_facts():
    store = KnowledgeStore({"custom key": "custom value"})
    assert store.fact_count == 1
    result = store.retrieve("query with key")
    assert result is not None
    assert "custom value" in result


def test_empty_store():
    store = KnowledgeStore({})
    assert store.fact_count == 0
    assert store.retrieve("anything") is None
