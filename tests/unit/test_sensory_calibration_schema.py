# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable sensor calibration contract
"""Exercise the calibration file format without loading personal data."""

import json
from pathlib import Path

import pytest
from tools.public_sensory_content import INTERFACE_SPECS

from tests.unit.sensory_contracts import contract

_DIGEST = ".".join(map(str, range(0, 256, 8)))
_ID = "female-v1"


def test_reference_profiles_and_legacy_counts() -> None:
    """Check the guide against the actual files and the published site catalogue."""
    root = Path(__file__).resolve().parents[2]
    profiles = json.loads((root / "tests/fixtures/sensory/calibration-v1.json").read_bytes())
    validator = contract("sensory-calibration")
    assert not validator.is_valid(profiles)
    assert set(profiles) == {"bp3d", "female", "male"}
    sites = {item.id for item in INTERFACE_SPECS}
    assert isinstance(validator.schema, dict)
    assert len(sites) == validator.schema["properties"]["sites"]["maxProperties"]

    expected = []
    total = legacy_total = 0
    for key, profile in sorted(profiles.items()):
        validator.validate(profile)
        assert profile["identity"] == f"{key}-v1"
        assert set(profile["sites"]) == sites
        legacy = profile["sites"].copy()
        del legacy["surface-emg"]
        assert len(legacy) == 19  # The original reference skins each had 19 positions.
        validator.validate({**profile, "sites": legacy})
        current = len(profile["sites"])
        expected.append((f"`{key}`", f"`{profile['identity']}`", str(current), str(len(legacy))))
        total += current
        legacy_total += len(legacy)
    expected.append(("All profiles", "", str(total), str(legacy_total)))

    guide = (root / "schemas/sensory-registration.md").read_text(encoding="utf-8")
    header = "| Profile key | Viewer identity | Current sites | Sites before surface EMG |"
    assert guide.count(header) == 1
    table = guide.split(header, 1)[1].split("\n\n", 1)[0]
    rows = [
        tuple(cell.strip() for cell in line.split("|")[1:-1]) for line in table.splitlines()[2:]
    ]
    assert rows == expected


def test_calibration_site_vocabulary() -> None:
    """Each published site is portable and internal aliases are excluded."""
    validator = contract("sensory-calibration")
    sites = {item.id: [0.1, -2, 4] for item in INTERFACE_SPECS}
    assert isinstance(validator.schema, dict)
    assert validator.schema["properties"]["sites"]["propertyNames"]["enum"] == sorted(sites)
    for identity in ("female-v1", "male-v1", "bp3d-v1"):
        validator.validate(dict(version=1, identity=identity, sites=sites))
    for prefix in ("", "z-", "zy-", "back-", "down-"):
        validator.validate(dict(version=1, identity=prefix + _DIGEST, sites=sites))


@pytest.mark.parametrize(
    "identity",
    [
        "female",
        "scan",
        "y-" + _DIGEST,
        _DIGEST[2:],
        _DIGEST + ".0",
        "0" + _DIGEST,
        "256" + _DIGEST[1:],
        _DIGEST + "\n",
        None,
    ],
)
def test_calibration_identity_is_specific(identity: str | None) -> None:
    """Exclude unknown models, extra bytes, malformed octets and invalid orientation."""
    assert not contract("sensory-calibration").is_valid(
        dict(version=1, identity=identity, sites={"head-imu": [1, 2, 3]})
    )


def test_calibration_coordinates_and_version() -> None:
    """A malformed second placement invalidates the entire document."""
    validator = contract("sensory-calibration")
    point = [1, 2, 3]
    sites = {"head-imu": point}
    payload = dict(version=1, identity=_ID, sites=sites)
    validator.validate(payload)
    for key in payload:
        assert not validator.is_valid({k: v for k, v in payload.items() if k != key})
    for invalid in (2, True, "1"):
        assert not validator.is_valid(dict(payload, version=invalid))
    assert not validator.is_valid(dict(payload, patient_id="unexpected"))
    invalid_sites: list[object] = [{}, [], {"head-motion": point}, {"unknown": point}]
    for other in invalid_sites:
        assert not validator.is_valid(dict(payload, sites=other))
    for bad in ([1, 2], [1, 2, 3, 4], [1, False, 3], [1, "2", 3], None):
        assert not validator.is_valid(dict(payload, sites={**sites, "chest-hr": bad}))
