# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scpn Knowledge
"""Unit contract tests for the SCPN ground-truth knowledge store."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from fluctara.scpn.knowledge import KnowledgeStore


def test_default_facts_count_and_built_in_retrieval() -> None:
    """Default construction loads seven facts and retrieves sky colour and layer counts."""
    store = KnowledgeStore()
    assert store.fact_count == 7
    sky = store.retrieve("What colour is the sky?")
    assert sky is not None
    assert "blue" in sky
    layers = store.retrieve("How many SCPN layers?")
    assert layers is not None
    assert "16" in layers


def test_retrieve_no_match() -> None:
    """An unmatched query returns ``None``."""
    store = KnowledgeStore()
    assert store.retrieve("xyzzy plugh") is None


def test_add_fact() -> None:
    """Adding a fact stores it for retrieval and increments ``fact_count``."""
    store = KnowledgeStore()
    store.add_fact("test topic", "test answer")
    result = store.retrieve("about topic")
    assert result is not None
    assert "test answer" in result
    assert store.fact_count == 8


def test_custom_and_empty_store() -> None:
    """Custom mappings replace defaults and an empty mapping retrieves ``None``."""
    store = KnowledgeStore({"custom key": "custom value"})
    assert store.fact_count == 1
    result = store.retrieve("query with key")
    assert result is not None
    assert "custom value" in result

    empty = KnowledgeStore({})
    assert empty.fact_count == 0
    assert empty.retrieve("anything") is None


def test_retrieve_matches_mixed_case_keys_and_preserves_display_casing() -> None:
    """Mixed-case keys match lowercased queries while preserving stored display casing."""
    store = KnowledgeStore({"Alpha Wave": "  10 Hz  "})
    store.add_fact("  SEC Metric  ", "coherent")
    assert store.retrieve("what is alpha?") == "Alpha Wave is 10 Hz"
    assert store.retrieve("CHECK SEC") == "SEC Metric is coherent"


def test_retrieve_handles_blank_queries_and_rejects_non_string_query() -> None:
    """Blank queries fold to ``None`` while non-string queries raise ``ValueError``."""
    store = KnowledgeStore()
    assert store.retrieve("") is None
    assert store.retrieve("   ") is None
    bad_query: Any = 42
    with pytest.raises(ValueError, match="query must be a string"):
        store.retrieve(bad_query)


def test_add_fact_and_init_reject_non_string_blank_or_control_char_fields() -> None:
    """Blank, control-character, or non-string keys and values raise ``ValueError``."""
    store = KnowledgeStore({})
    bad_pairs: tuple[tuple[Any, Any], ...] = (
        (123, "value"),
        ("key", None),
        ("", "value"),
        ("   ", "value"),
        ("key", ""),
        ("key", "   "),
        ("bad\x00key", "value"),
        ("key", "bad\nvalue"),
    )
    for bad_key, bad_value in bad_pairs:
        with pytest.raises(ValueError):
            store.add_fact(bad_key, bad_value)
    assert store.fact_count == 0

    with pytest.raises(ValueError):
        KnowledgeStore({"   ": "value"})


def test_load_from_catalogue_adds_named_value_only_utf8_and_fallback_parameters(
    tmp_path: Path,
) -> None:
    """Catalogue loading reads UTF-8 JSON, avoids empty parens, and falls back to IDs."""
    catalogue = tmp_path / "parameter_catalogue.json"
    catalogue.write_text(
        json.dumps(
            {
                "parameters": {
                    "alpha": {"name": "Alpha Rate", "value": 0.2, "description": "μV/Hz"},
                    "gamma": {"name": "   ", "value": 40},
                    "beta": {"description": "fallback description"},
                    "empty": {},
                    "   ": {"value": 1},
                }
            }
        ),
        encoding="utf-8",
    )

    store = KnowledgeStore({})
    assert store.load_from_catalogue(catalogue) == 3
    assert store.retrieve("alpha rate") == "alpha rate is 0.2 (μV/Hz)"
    assert store.retrieve("gamma") == "gamma is 40"
    assert store.retrieve("beta") == "beta is fallback description"


def test_load_from_catalogue_handles_missing_default_and_malformed_json(
    tmp_path: Path,
) -> None:
    """Missing/default empty catalogues load zero facts and malformed JSON fails closed."""
    assert KnowledgeStore({}).load_from_catalogue(tmp_path / "missing.json") == 0
    assert KnowledgeStore({}).load_from_catalogue() == 0

    bad_docs: tuple[tuple[str, object], ...] = (
        ("root_list.json", [1, 2]),
        ("params_list.json", {"parameters": []}),
        ("entry_scalar.json", {"parameters": {"p1": "scalar"}}),
        ("bad_desc.json", {"parameters": {"p1": {"description": 99}}}),
    )
    store = KnowledgeStore({})
    for filename, payload in bad_docs:
        path = tmp_path / filename
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError):
            store.load_from_catalogue(path)
    assert store.fact_count == 0
