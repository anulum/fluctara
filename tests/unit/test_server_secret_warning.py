# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Warning of a server without a configured secret
"""A development server without a configured secret says that its sessions will not last."""

from __future__ import annotations

import os
import runpy
import warnings

import pytest

from fluctara import server


def test_a_start_without_a_secret_warns_that_sessions_end_with_the_process() -> None:
    """The module is run again as a start would run it, once without and once with a secret."""
    path = str(server.__file__)
    secret = os.environ.pop("FLUCTARA_AUTH_SECRET")
    try:
        with pytest.warns(UserWarning, match="FLUCTARA_AUTH_SECRET not set"):
            started = runpy.run_path(path)
    finally:
        os.environ["FLUCTARA_AUTH_SECRET"] = secret
    assert callable(started["create_app"])
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        runpy.run_path(path)
