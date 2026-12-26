# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Synchroni recording layout and clock provenance
"""Check the recording schema and state what BrainFlow preserved about sample timing."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fluctara.contracts.frames import QualityAnnotation, QualitySeverity
from fluctara.devices.catalog import SYNCHRONI_RECORDINGS, SynchroniRecording


def matches_recording(
    model: SynchroniRecording, preset: int, descriptor: Mapping[str, Any]
) -> bool:
    """Require the exact default descriptor, including row order and clock position."""
    signals = model.eeg_count + int(model.ecg)
    expected: dict[str, object] = {
        "name": model.name,
        "sampling_rate": model.rate,
        "package_num_channel": 0,
        "eeg_channels": list(range(1, model.eeg_count + 1)),
        "timestamp_channel": signals + 1,
        "marker_channel": signals + 2,
        "num_rows": signals + 3,
    }
    if model.ecg:
        expected["ecg_channels"] = [signals]
    return preset == 0 and descriptor == expected


def recording_quality(board: int) -> list[QualityAnnotation]:
    """Identify missing sample flags and distinguish the EEG clock from ECG timing."""
    model = SYNCHRONI_RECORDINGS[board]
    # Checked 2026-12-26. SensorData.hpp:34-42 defines per-sample loss flags.
    # https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/third_party/synchroni/src/synchroni_wrapper.cpp#L510-L563
    warnings = [
        QualityAnnotation(
            code="sample_loss_unreported",
            severity=QualitySeverity.WARNING,
            detail="The BrainFlow recording omits the SDK loss flags for individual samples.",
        )
    ]
    if model.ecg:
        warnings.append(
            QualityAnnotation(
                code="ecg_alignment_unverified",
                severity=QualitySeverity.WARNING,
                channel_index=model.eeg_count,
                detail="BrainFlow pairs ECG by arrival order and stores only the EEG clock.",
            )
        )
    return warnings
