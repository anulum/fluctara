# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF missing-extension runtime test
"""Prove the SSGF bridge fails closed in a real Python-only installation."""

from __future__ import annotations

import unittest
from importlib.util import find_spec

from fluctara.scpn.ssgf import SSGFBridge


@unittest.skipIf(
    find_spec("fluctara_engine") is not None,
    "requires a Python environment without fluctara_engine",
)
class SSGFWithoutRustRuntimeTests(unittest.TestCase):
    def test_constructor_fails_closed_when_the_compiled_engine_is_absent(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "fluctara_engine not available"):
            SSGFBridge()


if __name__ == "__main__":
    unittest.main()
