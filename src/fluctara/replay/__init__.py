# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recorded-Signal Replay
"""Device-free biosignal replay: read recorded files and stream them as windows.

With no live hardware yet, recorded files stand in for a sensor so the closed-loop
DSP can be built and validated offline. :class:`EdfReader` reads EDF/EDF+ without a
third-party dependency; :class:`SignalReplay` streams a channel as fixed windows;
:func:`validate_eeg` replays a recording through FLUCTARA's Rust EEG DSP and reports
whether it behaves on real signals.
"""

from __future__ import annotations

from fluctara.replay.annotations import Annotation, parse_tals, read_annotations
from fluctara.replay.closed_loop import (
    ClosedLoopStep,
    ClosedLoopValidationReport,
    validate_closed_loop,
)
from fluctara.replay.coherence import (
    CoherenceAuditor,
    CoherenceValidationReport,
    CoherenceWindowResult,
    validate_coherence,
)
from fluctara.replay.ecg import detect_rr_intervals
from fluctara.replay.edf import EdfHeader, EdfReader, EdfSignalHeader
from fluctara.replay.hrv import HrvValidationReport, validate_hrv
from fluctara.replay.shadow_qualification import (
    CommandReceipt,
    InjectedFault,
    MeasurementReceipt,
    ShadowExpectation,
    ShadowQualificationReport,
    qualify_shadow_run,
)
from fluctara.replay.stream import SignalReplay, window_starts
from fluctara.replay.tcbo import TcboValidationReport, validate_tcbo
from fluctara.replay.validation import DspValidationReport, validate_eeg
from fluctara.replay.wfdb import WfdbHeader, WfdbReader, WfdbSignal

__all__ = [
    "Annotation",
    "ClosedLoopStep",
    "ClosedLoopValidationReport",
    "CommandReceipt",
    "InjectedFault",
    "MeasurementReceipt",
    "ShadowExpectation",
    "ShadowQualificationReport",
    "CoherenceAuditor",
    "CoherenceValidationReport",
    "CoherenceWindowResult",
    "DspValidationReport",
    "EdfHeader",
    "EdfReader",
    "EdfSignalHeader",
    "HrvValidationReport",
    "SignalReplay",
    "TcboValidationReport",
    "WfdbHeader",
    "WfdbReader",
    "WfdbSignal",
    "detect_rr_intervals",
    "parse_tals",
    "read_annotations",
    "qualify_shadow_run",
    "validate_closed_loop",
    "validate_coherence",
    "validate_eeg",
    "validate_hrv",
    "validate_tcbo",
    "window_starts",
]
