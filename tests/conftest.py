"""Shared test fixtures for Fluctara test suite."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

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
