# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Process-owned resource dispatch guard
"""Keep native workers distinguishable from abandoned database admissions.

The guard file belongs beside the local SQLite database and must not be removed
or replaced while any worker can be running. Kernel locks disappear on process
exit, independently of Python cleanup. This is not a distributed lock service.
"""

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class ResourceWorkersBusy(RuntimeError):
    """A live dispatch or reconciliation owns the incompatible kernel lock."""


@contextmanager
def resource_worker_guard(path: str, *, exclusive: bool = False) -> Iterator[str]:
    """Hold shared native-work ownership or exclusive local quiescence.

    The yielded device/inode identity must match persisted worker custody before
    abandoned work can be reconciled. Volatile in-memory stores have no durable
    quiescence proof and cannot enter exclusive recovery. Every native dispatcher
    sharing a file database must follow this protocol. Nonblocking acquisition
    never waits behind long native computation.
    """
    if path == ":memory:":
        if exclusive:
            raise ResourceWorkersBusy("Volatile storage cannot prove worker quiescence")
        yield "volatile"
        return
    database = Path(path).resolve()
    lock_path = database.with_name(database.name + ".resource-workers.lock")
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        try:
            fcntl.flock(descriptor, mode | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ResourceWorkersBusy("Resource workers or recovery are still active") from exc
        held, named = os.fstat(descriptor), lock_path.stat()
        if (held.st_dev, held.st_ino) != (named.st_dev, named.st_ino):
            raise ResourceWorkersBusy("Resource worker guard identity changed")
        yield f"{held.st_dev}:{held.st_ino}"
    finally:
        os.close(descriptor)
