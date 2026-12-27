# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Playwright E2E Configuration
"""Shared Playwright fixtures for e2e tests."""

from importlib.util import find_spec
from typing import Any

import pytest

if find_spec("playwright") is not None:
    from playwright.sync_api import expect

    # An assertion waits five seconds unless told otherwise, too short for a busy computer.
    expect.set_options(timeout=120_000)


@pytest.fixture(scope="session")
def browser_type_launch_args() -> dict[str, Any]:
    return {
        "headless": True,
        "args": ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
    }
