# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The first read of a new worker thread
"""A store checks its schema once, and a new thread can read while another connection writes."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.store import UserStore

type Read = Callable[[], object]


def _users(path: Path) -> Read:
    store = UserStore(path)
    return lambda: store.session_epoch("nobody")


def _email(path: Path) -> Read:
    store = EmailVerificationStore(path)
    return lambda: store.issue_count_since(
        user_id="nobody", email="a@example.org", purpose="verify", since=datetime.now(UTC)
    )


def _mfa(path: Path) -> Read:
    store = MFAStore(path)
    return lambda: store.is_enabled("nobody")


def _passkeys(path: Path) -> Read:
    store = PasskeyStore(path)
    return lambda: store.has_credentials("nobody")


def _in_new_thread(read: Read) -> object:
    """Read in a worker that has never used the store."""
    with ThreadPoolExecutor(max_workers=1) as worker:
        return worker.submit(read).result()


@pytest.mark.parametrize("open_store", [_users, _email, _mfa, _passkeys])
def test_a_new_thread_reads_beside_a_writer(
    open_store: Callable[[Path], Read], tmp_path: Path
) -> None:
    """The writer keeps its transaction open for the whole read."""
    path = tmp_path / "auth.db"
    read = open_store(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("CREATE TABLE held (id INTEGER)")
        assert not _in_new_thread(read)


@pytest.mark.parametrize(
    ("open_store", "table"),
    [(_users, "users"), (_email, "email_verification_tokens"), (_mfa, "mfa")],
)
def test_a_changed_or_replaced_file_is_checked_again(
    open_store: Callable[[Path], Read], table: str, tmp_path: Path
) -> None:
    """A lost table comes back, in the same file and in a new one at its place."""
    path = tmp_path / "auth.db"
    read = open_store(path)
    with closing(sqlite3.connect(path)) as other:
        other.execute(f"DROP TABLE {table}")
    assert not _in_new_thread(read)
    for left in tmp_path.iterdir():
        left.rename(tmp_path / f"old-{left.name}")
    assert not _in_new_thread(read)
    assert path.exists()
