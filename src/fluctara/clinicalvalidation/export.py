# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Export
"""Clinical data export: EDF+ header generation and BIDS metadata sidecar."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass
class EDFSignal:
    """One EDF signal: label, transducer, unit, physical and digital ranges, samples per record."""

    label: str  # e.g. "EEG Fp1", "ECG", "HRV RMSSD"
    transducer: str = ""
    physical_dimension: str = "uV"
    physical_min: float = -3200.0
    physical_max: float = 3200.0
    digital_min: int = -32768
    digital_max: int = 32767
    prefiltering: str = ""
    samples_per_record: int = 256


@dataclass
class EDFHeader:
    """EDF+ header (Kemp et al. 2003, European Data Format for biosignals).

    Builds a compliant 256-byte main header + 256-byte-per-signal headers.
    Actual signal data writing is delegated to the caller or an external library.
    """

    patient_id: str = "X X X X"
    recording_id: str = "Startdate X X X X"
    start_date: str = ""
    start_time: str = ""
    signals: list[EDFSignal] = field(default_factory=list)
    duration_s: float = 1.0  # data record duration in seconds
    num_records: int = -1  # -1 = unknown at write time

    def build_header_bytes(self) -> bytes:
        """Build the full EDF+ header as bytes."""
        now = datetime.now(UTC)
        date_str = self.start_date or now.strftime("%d.%m.%y")
        time_str = self.start_time or now.strftime("%H.%M.%S")
        ns = len(self.signals)
        header_size = 256 * (1 + ns)

        main = bytearray(256)
        self._put(main, 0, 8, "0")  # version
        self._put(main, 8, 80, self.patient_id)
        self._put(main, 88, 80, self.recording_id)
        self._put(main, 168, 8, date_str)
        self._put(main, 176, 8, time_str)
        self._put(main, 184, 8, str(header_size))
        self._put(main, 192, 44, "EDF+C")  # EDF+ continuous
        self._put(main, 236, 8, str(self.num_records))
        self._put(main, 244, 8, f"{self.duration_s:.6g}")
        self._put(main, 252, 4, str(ns))

        sig_header = bytearray(256 * ns)
        fields = [
            (0, 16, [s.label for s in self.signals]),
            (16, 80, [s.transducer for s in self.signals]),
            (96, 8, [s.physical_dimension for s in self.signals]),
            (104, 8, [str(s.physical_min) for s in self.signals]),
            (112, 8, [str(s.physical_max) for s in self.signals]),
            (120, 8, [str(s.digital_min) for s in self.signals]),
            (128, 8, [str(s.digital_max) for s in self.signals]),
            (136, 80, [s.prefiltering for s in self.signals]),
            (216, 8, [str(s.samples_per_record) for s in self.signals]),
            (224, 32, ["" for _ in self.signals]),  # reserved
        ]
        for field_offset, field_len, values in fields:
            for i, val in enumerate(values):
                start = field_offset * ns + i * field_len
                encoded = val[:field_len].ljust(field_len).encode("ascii", errors="replace")
                sig_header[start : start + field_len] = encoded

        return bytes(main) + bytes(sig_header)

    @staticmethod
    def _put(buf: bytearray, offset: int, length: int, value: str) -> None:
        encoded = value[:length].ljust(length).encode("ascii", errors="replace")
        buf[offset : offset + length] = encoded


@dataclass
class BIDSMetadata:
    """BIDS (Brain Imaging Data Structure) sidecar metadata for EEG/physio recordings.

    Conforms to BIDS v1.9 EEG extension (Pernet et al. 2019, Scientific Data).
    """

    task_name: str = "entrainment"
    task_description: str = "Binaural/isochronic entrainment protocol"
    institution_name: str = ""
    institution_address: str = ""
    manufacturer: str = "Fluctara"
    sampling_frequency: float = 256.0
    eeg_reference: str = "Cz"
    eeg_ground: str = "AFz"
    power_line_frequency: float = 50.0
    recording_type: str = "continuous"
    software_versions: str = "Fluctara Engine"
    protocol_id: str = ""
    protocol_name: str = ""
    session_duration_s: float = 0.0
    evs_grade: str | None = None
    evs_avg: float | None = None

    def to_json(self) -> str:
        """Return the BIDS ``*_eeg.json`` sidecar; optional fields only when set.

        The custom keys are ``FluctaraProtocolID``, ``FluctaraProtocolName``,
        ``FluctaraEVSGrade`` and ``FluctaraEVSAvg`` (spelled ``Fluctuara…`` before 2026-11-22).
        """
        sidecar = {
            "TaskName": self.task_name,
            "TaskDescription": self.task_description,
            "Manufacturer": self.manufacturer,
            "SamplingFrequency": self.sampling_frequency,
            "EEGReference": self.eeg_reference,
            "EEGGround": self.eeg_ground,
            "PowerLineFrequency": self.power_line_frequency,
            "RecordingType": self.recording_type,
            "SoftwareVersions": self.software_versions,
        }
        if self.institution_name:
            sidecar["InstitutionName"] = self.institution_name
        if self.institution_address:
            sidecar["InstitutionAddress"] = self.institution_address
        if self.protocol_id:
            sidecar["FluctaraProtocolID"] = self.protocol_id
        if self.protocol_name:
            sidecar["FluctaraProtocolName"] = self.protocol_name
        if self.session_duration_s:
            sidecar["RecordingDuration"] = self.session_duration_s
        if self.evs_grade:
            sidecar["FluctaraEVSGrade"] = self.evs_grade
        if self.evs_avg is not None:
            sidecar["FluctaraEVSAvg"] = self.evs_avg
        return json.dumps(sidecar, indent=2)

    def to_participants_row(self, participant_id: str, age: int | None = None) -> dict[str, Any]:
        """Row for BIDS participants.tsv."""
        row: dict[str, Any] = {"participant_id": participant_id}
        if age is not None:
            row["age"] = age
        return row


@dataclass
class ConsentLedger:
    """Tracks informed consent versions and signatures for clinical data export."""

    @dataclass
    class Entry:
        """One signed consent: version, time, data use, retention, and withdrawal."""

        user_id: str
        consent_version: str
        signed_at: str
        data_use: str = "research"
        retention_years: int = 10
        withdrawn: bool = False
        withdrawn_at: str | None = None

    _entries: dict[str, list[Entry]] = field(default_factory=dict)

    def record_consent(
        self,
        user_id: str,
        consent_version: str,
        data_use: str = "research",
        retention_years: int = 10,
    ) -> Entry:
        """Append a signed consent for ``user_id`` and return it."""
        entry = self.Entry(
            user_id=user_id,
            consent_version=consent_version,
            signed_at=datetime.now(UTC).isoformat(),
            data_use=data_use,
            retention_years=retention_years,
        )
        self._entries.setdefault(user_id, []).append(entry)
        return entry

    def withdraw_consent(self, user_id: str) -> bool:
        """Withdraw the latest consent; ``False`` without one or when it is already withdrawn."""
        entries = self._entries.get(user_id, [])
        if not entries:
            return False
        latest = entries[-1]
        if latest.withdrawn:
            return False
        latest.withdrawn = True
        latest.withdrawn_at = datetime.now(UTC).isoformat()
        return True

    def is_consented(self, user_id: str) -> bool:
        """Whether the latest consent exists and is not withdrawn."""
        entries = self._entries.get(user_id, [])
        if not entries:
            return False
        return not entries[-1].withdrawn

    def get_history(self, user_id: str) -> list[Entry]:
        """Return the user's consents, oldest first."""
        return list(self._entries.get(user_id, []))
