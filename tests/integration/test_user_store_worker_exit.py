# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account database lifetime on request workers
"""Check the lifetime of an actual SQLite write-ahead log across worker exits."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fluctara.platform.store import UserStore


def test_last_worker_releases_account_database(tmp_path: Path) -> None:
    """An explicit close and a worker exit each release only the calling thread's handle."""
    database = tmp_path / "accounts.db"
    wal = database.with_name(database.name + "-wal")
    store = UserStore(database)
    try:
        account = store.create_user("worker@example.org", "Worker", "test-only")
        store.close_thread_connection()
        assert not wal.exists()

        with ThreadPoolExecutor(max_workers=1) as first:
            assert first.submit(store.get_user, account.id).result() == account
            assert wal.exists()
            first.submit(store.close_thread_connection).result()
            assert not wal.exists()
            assert first.submit(store.session_epoch, account.id).result() == 0

            with ThreadPoolExecutor(max_workers=1) as second:
                assert second.submit(store.get_user, account.id).result() == account
            assert wal.exists()
            assert first.submit(store.get_user, account.id).result() == account

        assert not wal.exists()
        assert store.get_user(account.id) == account
    finally:
        store.close()
