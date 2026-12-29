# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Objects of the process that their first caller makes
"""One maker for each object that a process creates at its first use.

Many modules hold one object for the whole process (a store, a catalogue, an engine) and
create it when somebody first asks. FastAPI runs ordinary route functions on several
threads, so two requests that arrive right after a start can both find nothing there. Each
then makes its own object: whatever the first caller put into the lost one is gone, and two
stores that open a new database together can fail with "database is locked".

:func:`made_once` closes that window. The module imports nothing from the package, so every
layer can use it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from functools import wraps


def made_once[**P, T](provider: Callable[P, T]) -> Callable[P, T]:
    """Let one thread at a time run ``provider``, so the first caller makes the shared object.

    The others wait for it and receive the same object. The same thread may enter again,
    for a provider that reaches itself while it creates the object.

    Parameters
    ----------
    provider : Callable[P, T]
        A function that returns the object of its module and creates it when there is none.

    Returns
    -------
    Callable[P, T]
        ``provider`` behind a lock of its own.
    """
    lock = threading.RLock()

    @wraps(provider)
    def one_at_a_time(*args: P.args, **kwargs: P.kwargs) -> T:
        with lock:
            return provider(*args, **kwargs)

    return one_at_a_time
