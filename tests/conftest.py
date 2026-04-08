# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Fixtures
"""Shared test fixtures for Fluctara test suite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_PATH = PROJECT_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    # Keep tests importable even if the repo was moved after the venv was created.
    sys.path.insert(0, str(SRC_PATH))

from fluctara.platform.auth import create_token  # noqa: E402
from fluctara.server import _AUTH_SECRET, create_app  # noqa: E402

_TEST_TOKEN = create_token("test_user", _AUTH_SECRET)


def make_authed_client(app=None):
    """Create a TestClient with auth headers for module-level use."""
    c = TestClient(app or create_app())
    c.headers["Authorization"] = f"Bearer {_TEST_TOKEN}"
    return c


@pytest.fixture(scope="session")
def app():
    return create_app()


@pytest.fixture
def client(app):
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {_TEST_TOKEN}"
    return c
