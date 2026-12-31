# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Pytest report on changes to module globals
"""Load with ``python -m pytest -p tests.module_state`` to diagnose order dependence."""

from __future__ import annotations

from collections.abc import Generator

import pytest

from tests.module_globals import Snapshot, changes, snapshot

_BEFORE = pytest.StashKey[Snapshot]()
_REPORT = pytest.StashKey[list[str]]()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(
    item: pytest.Item, nextitem: pytest.Item | None
) -> Generator[None, object, object]:
    """Wrap each consecutive group of items from one file, including fixture teardown."""
    stash = item.config.stash
    if _BEFORE not in stash:
        stash[_BEFORE] = snapshot()
    result = yield
    if (
        nextitem is None
        or item.path != nextitem.path
        or item.session.shouldfail
        or item.session.shouldstop
    ):
        before = stash[_BEFORE]
        del stash[_BEFORE]
        path = item.nodeid.split("::", 1)[0]
        for change in changes(before, snapshot()):
            stash.setdefault(_REPORT, []).append(f"{path}  {change}")
    return result


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    """List only affected files, kinds of change and qualified names."""
    if _REPORT in config.stash:
        terminalreporter.section("Fluctara module state")
        for line in config.stash[_REPORT]:
            terminalreporter.write_line(line)
