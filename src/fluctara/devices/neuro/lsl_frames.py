# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared LSL Chunk-to-SignalFrame Builder
"""Pure canonical frame construction shared by live LSL streaming and bench replay.

Keeping :func:`build_lsl_chunk_frame` and :class:`LslChunkClockState` in a
dependency-light module guarantees that :class:`~fluctara.devices.neuro.lsl_adapter.LslAdapter`
and :func:`~fluctara.devices.bench.replay.replay_lsl_capture` execute the exact
same scaling, clock-correction projection, and quality-annotation logic.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from fluctara.contracts.frames import (
    QualityAnnotation,
    QualitySeverity,
    SignalFrame,
    TimeOrigin,
    TimeRole,
)
from fluctara.devices.frames import SignalFrameFactory
from fluctara.devices.neuro.lsl_xml import (
    LSL_XML_FALLBACK_QUALITY_CODE,
    LslChannelSpec,
    scale_lsl_channels,
    unit_warning_detail,
)

_MAX_TIME_NS = 2**64 - 1


@dataclass(frozen=True)
class LslChunkClockState:
    """Clock-correction anchor snapshot paired with one pulled LSL chunk.

    Attributes
    ----------
    offset_s : float
        Measured ``inlet.time_correction()`` offset in seconds.
    anchor_lsl_s : float
        Local ``pylsl.local_clock()`` reading taken when ``anchor_mono_ns`` was read.
    anchor_mono_ns : int
        Host monotonic clock reading in nanoseconds paired with ``anchor_lsl_s``.
    uncertainty_ns : int
        Conservative residual clock-sync uncertainty bound in nanoseconds.
    """

    offset_s: float
    anchor_lsl_s: float
    anchor_mono_ns: int
    uncertainty_ns: int

    def corrected_ns(self, remote_s: float) -> int | None:
        """Project a source time only when the frame can carry the clock estimate."""
        delta_ns = (remote_s + self.offset_s - self.anchor_lsl_s) * 1e9
        if not math.isfinite(delta_ns) or not 0 <= self.uncertainty_ns <= _MAX_TIME_NS:
            return None
        # Keep the original lower bound for samples preceding the monotonic epoch.
        ticks = max(0, self.anchor_mono_ns + round(delta_ns))
        return ticks if ticks <= _MAX_TIME_NS else None


LslChunkSink = Callable[[list[list[float]], list[float], LslChunkClockState | None, int], None]


def build_lsl_chunk_frame(
    factory: SignalFrameFactory,
    raw_channel_major: list[list[float]],
    specs: tuple[LslChannelSpec, ...],
    timestamps: list[float],
    *,
    sequence: int,
    arrival_mono_ns: int,
    clock_state: LslChunkClockState | None,
    metadata_warning: str | None = None,
) -> SignalFrame:
    """Build one canonical :class:`SignalFrame` from a raw LSL chunk and clock anchor.

    Applies exact ``10**scale_exponent`` per-channel scaling from ``specs``,
    projects remote LSL timestamps onto the host monotonic clock when
    ``clock_state`` is available, and attaches explicit warning annotations
    when clock sync or ``<desc>`` XML metadata fell back to defaults.
    """
    scaled = scale_lsl_channels(raw_channel_major, specs)
    base_quality: list[QualityAnnotation] = []
    if metadata_warning is not None:
        base_quality.append(
            QualityAnnotation(
                code=LSL_XML_FALLBACK_QUALITY_CODE,
                severity=QualitySeverity.WARNING,
                channel_index=None,
                detail=metadata_warning[:256],
            )
        )
    unit_quality: list[QualityAnnotation] = []
    for spec in specs:
        if spec.unit_warning_code is not None:
            detail = unit_warning_detail(
                channel_id=spec.channel_id,
                unit_ucum=spec.unit_ucum,
                warning_code=spec.unit_warning_code,
            )
            unit_quality.append(
                QualityAnnotation(
                    code=spec.unit_warning_code,
                    severity=QualitySeverity.WARNING,
                    channel_index=spec.index,
                    detail=detail[:256],
                )
            )
    if timestamps and clock_state is not None:
        remote_last_s = float(timestamps[-1])
        corrected_last_ns = clock_state.corrected_ns(remote_last_s)
        corrected_first_ns = clock_state.corrected_ns(float(timestamps[0]))
        if corrected_last_ns is not None and corrected_first_ns is not None:
            return factory.build(
                scaled,
                ticks=corrected_last_ns,
                sequence=sequence,
                quality=[*base_quality, *unit_quality],
                time_role=TimeRole.EXPERIMENT_CORRECTED,
                time_origin=TimeOrigin.CORRECTED_ESTIMATE,
                uncertainty_ns=clock_state.uncertainty_ns,
                extensions={
                    "source_timestamp_ns": corrected_last_ns,
                    "source_timestamp_first_ns": corrected_first_ns,
                    "arrival_monotonic_ns": arrival_mono_ns,
                    "clock_drift_ns": corrected_last_ns - arrival_mono_ns,
                    "lsl_remote_timestamp_s": remote_last_s,
                    "lsl_time_correction_s": clock_state.offset_s,
                    "lsl_clock_uncertainty_ns": clock_state.uncertainty_ns,
                },
            )
    unverified = QualityAnnotation(
        code="lsl_source_clock_unverified",
        severity=QualitySeverity.WARNING,
        channel_index=None,
        detail="LSL timestamps retained outside device-time authority",
    )
    return factory.build(
        scaled,
        ticks=arrival_mono_ns,
        sequence=sequence,
        quality=[*base_quality, unverified, *unit_quality],
    )
