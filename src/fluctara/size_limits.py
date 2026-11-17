# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Byte limits shared by request admission and the contracts that enforce them
"""Byte limits that the server reads at import time.

The server configures request admission before any route module is loaded, so
the limits it needs live here, in a module that imports nothing from the
package. The contracts that enforce the same limits import them from this module,
which keeps admission and validation on one number.
"""

from __future__ import annotations

#: Largest portable experience archive accepted for import, in bytes (258 MiB).
#: Request admission streams the import body up to this size; the experience
#: bundle contract refuses manifests whose files add up to more.
MAX_EXPERIENCE_BYTES = 258 * 2**20
