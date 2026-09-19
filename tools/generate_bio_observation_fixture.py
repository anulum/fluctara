# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproducible non-human EDF observation fixture
"""Generate the tiny, versioned synthetic EDF-16 observation asset.

Run ``.venv/bin/python -m tools.generate_bio_observation_fixture`` from the backend
repository root. No person or device supplied this recording.
The source digital values and licence live in tests/fixtures/acquisition_replay_v1.json.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, cast

import numpy as np
from tests.unit._edf_fixture import DIG, PHYS, write_edf

SOURCE = Path("tests/fixtures/acquisition_replay_v1.json")
DESTINATION = Path("src/fluctara/biometrics/data/synthetic_observation_v1.edf")
SOURCE_SHA256 = "93b18326ab953d5276d4d90694e5dff3bf0a97dda9e052c1396853d2950428d4"


def main() -> None:
    """Write the exact two-channel EDF-16 asset and print its SHA-256 digest."""
    raw = SOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("acquisition fixture source digest changed")
    dataset = cast(dict[str, Any], json.loads(raw))
    if dataset["schema"] != "fluctara.acquisition-replay-fixture.v1":
        raise ValueError("acquisition fixture schema changed")
    gain = (PHYS[1] - PHYS[0]) / (DIG[1] - DIG[0])
    channels = [
        np.asarray([PHYS[0] + (sample - DIG[0]) * gain for sample in channel["digital_samples"]])
        for channel in dataset["channels"]
    ]
    sample_rate = int(dataset["sample_rate_hz"])
    samples_per_record = sample_rate * int(dataset["record_duration_s"])
    if not channels or any(len(channel) != samples_per_record for channel in channels):
        raise ValueError("acquisition fixture must be exactly one complete EDF record")
    DESTINATION.parent.mkdir(parents=True, exist_ok=True)
    write_edf(
        DESTINATION,
        channels,
        [samples_per_record] * len(channels),
        n_records=1,
        record_duration=dataset["record_duration_s"],
        labels=[channel["label"] for channel in dataset["channels"]],
    )
    print(f"sha256:{hashlib.sha256(DESTINATION.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
