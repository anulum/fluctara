"""Shared test fixtures for Fluctara test suite."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.server import create_app


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
def client(app):
    return TestClient(app)
