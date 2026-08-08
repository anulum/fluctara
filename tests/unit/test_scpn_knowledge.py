# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scpn Knowledge
"""Tests for the SCPN knowledge store."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import fluctara.scpn.knowledge as knowledge_module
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


def test_load_from_catalogue_adds_named_and_fallback_parameters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_dir = tmp_path / "scpn"
    catalogue = package_dir / "data" / "parameter_catalogue.json"
    catalogue.parent.mkdir(parents=True)
    catalogue.write_text(
        json.dumps(
            {
                "parameters": {
                    "alpha": {"name": "Alpha Rate", "value": 0.2, "description": "Hz"},
                    "beta": {"description": "fallback description"},
                    "empty": {},
                }
            }
        )
    )
    monkeypatch.setattr(knowledge_module, "Path", lambda *_args: package_dir / "knowledge.py")

    store = KnowledgeStore({})
    assert store.load_from_catalogue() == 2
    assert "0.2 (Hz)" in (store.retrieve("alpha rate") or "")
    assert "fallback description" in (store.retrieve("beta") or "")


def test_load_from_catalogue_returns_zero_when_file_is_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(knowledge_module, "Path", lambda *_args: tmp_path / "missing.py")
    assert KnowledgeStore({}).load_from_catalogue() == 0
