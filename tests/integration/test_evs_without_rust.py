# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS missing-extension runtime test
"""Prove the public EVS constructor fails closed in a real Python-only install."""

from __future__ import annotations

import unittest
from importlib.util import find_spec

from fluctara.evs.scorer import EVSScorer


@unittest.skipIf(
    find_spec("fluctara_engine") is not None,
    "requires a Python environment without fluctara_engine",
)
class EVSWithoutRustRuntimeTests(unittest.TestCase):
    def test_constructor_fails_closed_when_the_compiled_engine_is_absent(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "requires the compiled Rust extension"):
            EVSScorer()


if __name__ == "__main__":
    unittest.main()
