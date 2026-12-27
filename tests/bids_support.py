# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG test support
"""Share EEG recordings and byte comparisons across BIDS export tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fluctara.research import BidsChannelSpec, BidsEegRecording, BidsEventRecord


def sample_recording(
    participant_id: str,
    *,
    session_label: str | None = "01",
    run_label: str | None = "01",
    software_filters: str | dict[str, Any] = "n/a",
) -> BidsEegRecording:
    """Return a valid two-channel, three-sample recording for ``participant_id``."""
    return BidsEegRecording(
        participant_id=participant_id,
        task_name="entrainment",
        sampling_frequency_hz=250.0,
        channels=(
            BidsChannelSpec(name="Fp1", sampling_frequency_hz=250.0),
            BidsChannelSpec(name="O1", sampling_frequency_hz=250.0),
        ),
        samples_uv=((12.5, -8.25), (14.0, -7.5), (10.25, -9.0)),
        events=(
            BidsEventRecord(onset_s=0.0, duration_s=1.0, trial_type="baseline"),
            BidsEventRecord(onset_s=1.0, duration_s=2.0, trial_type="phase_lock", value="10Hz"),
        ),
        power_line_frequency_hz=50.0,
        eeg_reference="CMS/DRL",
        manufacturer="OpenBCI",
        software_filters=software_filters,
        session_label=session_label,
        run_label=run_label,
    )


def dataset_snapshot(folder: Path) -> dict[Path, bytes | None]:
    """Include empty directories to catch abandoned staging or backup paths."""
    return {
        path.relative_to(folder): path.read_bytes() if path.is_file() else None
        for path in folder.rglob("*")
    }
