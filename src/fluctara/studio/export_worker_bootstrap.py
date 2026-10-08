# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio startup and orphan deadline
"""Arm an independent finite alarm before importing renderer dependencies."""

import runpy
import signal
import sys


def main() -> None:
    """Consume a bounded integer budget and enter only the fixed Studio worker.

    The remaining arguments belong to the existing worker CLI. This bootstrap
    accepts no caller-selected module, command or code. SIGALRM remains effective
    if the controller dies while imports or database construction are unfinished.
    """
    try:
        seconds = int(sys.argv[1])
        if not 1 <= seconds <= 21600:
            raise SystemExit(2)
    except (IndexError, ValueError):
        raise SystemExit(2) from None
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    sys.argv = ["fluctara.studio.export_worker_execute", *sys.argv[2:]]
    runpy.run_module("fluctara.studio.export_worker_execute", run_name="__main__")


if __name__ == "__main__":
    main()
