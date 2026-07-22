# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Presets
"""Unit tests for the built-in preset catalogue and PresetLibrary CRUD/search.

Relocated from the dissolved test_platform_extended.py bucket, which was the only
cover of the base PresetLibrary (the ORM preset store is tested separately in
test_orm_presets.py).
"""

from __future__ import annotations

from fluctara.platform.presets import BUILT_IN, PresetLibrary


def test_builtin_presets() -> None:
    assert "deep_relaxation" in BUILT_IN
    assert "gamma_40hz" in BUILT_IN


def test_preset_manager_crud() -> None:
    mgr = PresetLibrary()
    p = mgr.create_user_preset("My Beat", 10.0, 200.0, 20)
    assert mgr.get_preset(p.preset_id) is not None
    assert mgr.delete_user_preset(p.preset_id)
    assert mgr.get_preset(p.preset_id) is None


def test_preset_search() -> None:
    mgr = PresetLibrary()
    results = mgr.search("relaxation")
    assert len(results) > 0


def test_get_builtin_returns_catalogue_copy() -> None:
    mgr = PresetLibrary()
    builtin = mgr.get_builtin()
    assert "deep_relaxation" in builtin
    assert builtin is not BUILT_IN  # a copy, so callers cannot mutate the catalogue


def test_list_all_with_and_without_category_filter() -> None:
    mgr = PresetLibrary()
    mgr.create_user_preset("Custom", 8.0, 180.0, 15)
    unfiltered = mgr.list_all()
    assert len(unfiltered) >= len(mgr.get_builtin()) + 1
    # filtering by an existing preset's category exercises the category branch
    category = unfiltered[0].category
    filtered = mgr.list_all(category=category)
    assert filtered
    assert all(p.category == category for p in filtered)
