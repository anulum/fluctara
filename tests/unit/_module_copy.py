# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fresh module copies for import-time decisions
"""Run a module's source again as a separate copy to check what it decides at import.

Reloading the real module replaces its classes and enum members in place, so tests that
imported them earlier then compare old and new objects and fail far from the cause. A
copy under its own name leaves the real module, and everything imported from it, alone.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Mapping
from types import ModuleType

import pytest


def fresh_copy(
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    *,
    modules: Mapping[str, ModuleType | None] | None = None,
    environment: Mapping[str, str] | None = None,
) -> ModuleType:
    """Execute ``module``'s source as a new module and return it.

    Parameters
    ----------
    module:
        The real module whose import-time decision is checked.
    monkeypatch:
        The test's monkeypatch; every change is undone before this returns.
    modules:
        Entries placed in ``sys.modules`` while the copy runs, ``None`` making an
        import fail as an absent package does.
    environment:
        Environment variables set while the copy runs.
    """
    path = module.__file__
    assert path is not None
    name = f"{module.__name__}__fresh_copy"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    copy = importlib.util.module_from_spec(spec)
    with monkeypatch.context() as isolated:
        for key, value in (modules or {}).items():
            isolated.setitem(sys.modules, key, value)
        for variable, setting in (environment or {}).items():
            isolated.setenv(variable, setting)
        isolated.setitem(sys.modules, name, copy)
        spec.loader.exec_module(copy)
    return copy
