# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Startup benchmark: verify create_app() completes and returns valid app."""

from __future__ import annotations

import time

from fluctara.server import create_app


def test_create_app_succeeds():
    app = create_app()
    assert app is not None


def test_create_app_has_routes():
    app = create_app()
    assert len(app.routes) > 100


def test_create_app_timing():
    start = time.perf_counter()
    create_app()
    elapsed = time.perf_counter() - start
    # create_app itself should be under 10s even on slow machines
    # (module imports happen before this, in the test runner)
    assert elapsed < 10.0, f"create_app took {elapsed:.1f}s"
