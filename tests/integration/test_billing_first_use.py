# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test that the first requests after a start share one billing database
"""Threads that ask for a plan at the same moment open the membership database once."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HANG_S = 300
FIRST_USE = """
import json
import threading
from concurrent.futures import ThreadPoolExecutor

from fluctara.api.v1.billing import billing_engine

THREADS = 16
together = threading.Barrier(THREADS)


def ask(_: int) -> str:
    together.wait()
    try:
        return f"engine {id(billing_engine())}"
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


with ThreadPoolExecutor(THREADS) as pool:
    print(json.dumps(sorted(set(pool.map(ask, range(THREADS))))))
"""


def test_the_first_requests_after_a_start_share_one_engine(tmp_path: Path) -> None:
    """Sixteen threads of a new process get the same engine, and none meets a locked database."""
    ended = subprocess.run(
        [sys.executable, "-c", FIRST_USE],
        env={**os.environ, "FLUCTARA_BILLING_DB_PATH": str(tmp_path / "billing.db")},
        capture_output=True,
        text=True,
        timeout=HANG_S,
        check=True,
    )
    answers = json.loads(ended.stdout.splitlines()[-1])
    assert len(answers) == 1, answers
    assert answers[0].startswith("engine ")
