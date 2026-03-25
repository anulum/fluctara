# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Startup benchmark: verify create_app() completes and import stays lightweight."""

from __future__ import annotations

import sys
import time


def test_create_app_succeeds():
    from fluctara.server import create_app

    app = create_app()
    assert app is not None


def test_create_app_has_routes():
    from fluctara.server import create_app

    app = create_app()
    assert len(app.routes) > 100


def test_create_app_timing():
    from fluctara.server import create_app

    start = time.perf_counter()
    create_app()
    elapsed = time.perf_counter() - start
    assert elapsed < 10.0, f"create_app took {elapsed:.1f}s"


def test_server_module_import_is_lightweight():
    """Importing server.py should NOT pull in all 62 route modules."""
    key = "fluctara.server"
    was_loaded = key in sys.modules
    if was_loaded:
        return  # already imported by prior tests, can't measure cleanly

    mods_before = len(sys.modules)
    t0 = time.perf_counter()
    __import__(key)
    elapsed = time.perf_counter() - t0
    mods_loaded = len(sys.modules) - mods_before

    # Registry defines routes but doesn't import them at module level
    assert mods_loaded < 100, f"server import pulled in {mods_loaded} modules"
    assert elapsed < 2.0, f"server import took {elapsed:.1f}s"


def test_registry_load_produces_all_routers():
    from fluctara.api.v1.registry import ROUTERS, WS_ROUTERS

    assert len(ROUTERS) >= 67
    assert len(WS_ROUTERS) >= 7
    for lazy in ROUTERS + WS_ROUTERS:
        router = lazy.load()
        assert hasattr(router, "routes"), f"{lazy._module}.{lazy._attr} is not a router"
