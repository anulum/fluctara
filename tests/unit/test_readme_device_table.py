# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device table of the README against the catalogue
"""The README names every catalogued device, each under the status of the catalogue."""

from __future__ import annotations

from pathlib import Path

import pytest

from fluctara.devices.catalog import DEVICE_CATALOG, IntegrationStatus

_README = Path(__file__).resolve().parents[2] / "README.md"
_SERIES = "ANT Neuro eego "


@pytest.mark.parametrize(
    ("heading", "status"),
    [
        (
            "| **Adapter implemented, unqualified**",
            IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
        ),
        ("| **Simulated**", IntegrationStatus.SIMULATED),
        ("| **Not integrated**", IntegrationStatus.NOT_INTEGRATED),
    ],
)
def test_readme_lists_the_devices_of_each_status(heading: str, status: IntegrationStatus) -> None:
    """A device whose status changes must move to the other row in the same commit."""
    (row,) = [
        ln for ln in _README.read_text(encoding="utf-8").splitlines() if ln.startswith(heading)
    ]
    listed = [name.removeprefix(_SERIES) for name in row.split("|")[2].strip().split(", ")]
    catalogued = [
        info.display_name.removeprefix(_SERIES)
        for info in DEVICE_CATALOG.values()
        if info.integration is status
    ]
    assert sorted(listed) == sorted(catalogued)
