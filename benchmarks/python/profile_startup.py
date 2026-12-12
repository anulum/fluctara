# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Application factory profile
"""Print one JSON sample from a fresh interpreter via python -m benchmarks.python.profile_startup.

Measure the first application construction separately from importing the server
and constructing a second application with the module cache populated. No ASGI
lifespan or request runs in this benchmark.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from benchmarks.python.profile_audio_http import _configure_environment


def _clock() -> tuple[float, float]:
    """Sample elapsed time and CPU consumed by the process in seconds."""
    return time.perf_counter(), time.process_time()


def _interval(start: tuple[float, float], end: tuple[float, float]) -> dict[str, float]:
    """Report elapsed and process CPU seconds for one stage."""
    return {"wall_s": end[0] - start[0], "cpu_s": end[1] - start[1]}


def main() -> None:
    """Build two real applications against disposable stores and report stage costs."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for key in tuple(os.environ):
            if key.startswith("FLUCTARA_"):
                del os.environ[key]
        _configure_environment(root)
        start = _clock()
        from fluctara.server import create_app

        imported = _clock()
        first = create_app()
        cold = _clock()
        second = create_app()
        warm = _clock()
        print(
            json.dumps(
                {
                    "server_import": _interval(start, imported),
                    "first_factory": _interval(imported, cold),
                    "repeat_factory": _interval(cold, warm),
                    "top_level_routes": [len(first.routes), len(second.routes)],
                }
            )
        )


if __name__ == "__main__":
    main()
