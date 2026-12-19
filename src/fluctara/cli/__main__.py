# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Command line run as a module
"""Run the Fluctara command line with ``python -m fluctara.cli``."""

from __future__ import annotations

import sys

from fluctara.cli import main

if __name__ == "__main__":
    sys.exit(main())
