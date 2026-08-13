# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN missing-extension runtime tests
"""Prove the SCPN bridges fail closed in a real Python-only installation."""

from __future__ import annotations

import unittest
from importlib.util import find_spec

from fluctara.scpn.bridge import SCPNBridge, StochasticSCPNBridge


@unittest.skipIf(
    find_spec("fluctara_engine") is not None,
    "requires a Python environment without fluctara_engine",
)
class SCPNWithoutRustRuntimeTests(unittest.TestCase):
    def test_upde_bridge_constructor_fails_closed_without_the_compiled_engine(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "fluctara_engine not available"):
            SCPNBridge()

    def test_stochastic_bridge_constructor_fails_closed_without_the_compiled_engine(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "fluctara_engine not available"):
            StochasticSCPNBridge()


if __name__ == "__main__":
    unittest.main()
