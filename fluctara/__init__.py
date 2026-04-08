# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Checkout Import Shim
"""Make the checkout importable without depending on a stale editable install."""

from __future__ import annotations

from pathlib import Path

_PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "src" / "fluctara"
_INIT_FILE = _PACKAGE_ROOT / "__init__.py"

__file__ = str(_INIT_FILE)
__path__ = [str(_PACKAGE_ROOT)]

if __spec__ is not None:
    __spec__.submodule_search_locations = __path__

with _INIT_FILE.open("rb") as handle:
    exec(compile(handle.read(), __file__, "exec"), globals(), globals())
