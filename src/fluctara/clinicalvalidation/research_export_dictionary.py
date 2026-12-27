# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research data dictionary
"""Select variable definitions and render the same definitions for JSON and CSV."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fluctara.clinicalvalidation.research_export_model import DataType, _iso, _now

type VariableTables = dict[str, dict[str, dict[str, str]]]

_DATA_DICTIONARY: VariableTables = {
    "sessions": {
        "session_id": {"type": "string", "description": "Session identifier"},
        "participant_id": {
            "type": "string",
            "description": "Participant identifier, pseudonymized when requested",
        },
        "start_time": {"type": "datetime", "description": "Session start time"},
        "end_time": {"type": "datetime", "description": "Session end time"},
        "duration_seconds": {"type": "float", "description": "Session duration"},
        "protocol_id": {"type": "string", "description": "Protocol identifier"},
        "beat_frequency": {"type": "float", "description": "Beat frequency in hertz"},
        "carrier_frequency": {
            "type": "float",
            "description": "Carrier frequency in hertz",
        },
    },
    "questionnaires": {
        "response_id": {"type": "string", "description": "Response identifier"},
        "participant_id": {"type": "string", "description": "Participant identifier"},
        "session_id": {"type": "string", "description": "Associated session identifier"},
        "questionnaire_id": {
            "type": "string",
            "description": "Questionnaire template identifier",
        },
        "timing": {"type": "string", "description": "Assessment timing"},
        "timestamp": {"type": "datetime", "description": "Submission timestamp"},
        "response_value": {"type": "mixed", "description": "Participant response"},
    },
    "eeg": {
        "timestamp": {"type": "float", "description": "Sample timestamp"},
        "channel": {"type": "string", "description": "EEG channel name"},
        "voltage": {"type": "float", "description": "Voltage in microvolts"},
        "quality": {"type": "float", "description": "Signal quality"},
        "delta_power": {"type": "float", "description": "Delta-band power"},
        "theta_power": {"type": "float", "description": "Theta-band power"},
        "alpha_power": {"type": "float", "description": "Alpha-band power"},
        "beta_power": {"type": "float", "description": "Beta-band power"},
        "gamma_power": {"type": "float", "description": "Gamma-band power"},
    },
    "biometrics": {
        "timestamp": {"type": "datetime", "description": "Measurement timestamp"},
        "heart_rate": {"type": "float", "description": "Heart rate in BPM"},
        "hrv_rmssd": {"type": "float", "description": "RMSSD in milliseconds"},
        "hrv_sdnn": {"type": "float", "description": "SDNN in milliseconds"},
        "stress_index": {"type": "float", "description": "Stress score"},
        "coherence": {"type": "float", "description": "Coherence score"},
    },
    "effectiveness": {
        "session_id": {"type": "string", "description": "Associated session identifier"},
        "overall_score": {"type": "float", "description": "Composite score"},
        "biometric_score": {"type": "float", "description": "Biometric contribution"},
        "subjective_score": {"type": "float", "description": "Self-report contribution"},
        "entrainment_score": {"type": "float", "description": "Entrainment contribution"},
        "engagement_score": {"type": "float", "description": "Engagement contribution"},
    },
    "audio_params": {
        "preset_id": {"type": "string", "description": "Preset identifier"},
        "carrier_frequency": {"type": "float", "description": "Carrier frequency"},
        "beat_frequency": {"type": "float", "description": "Beat frequency"},
        "modulation_depth": {"type": "float", "description": "Modulation depth"},
        "volume": {"type": "float", "description": "Relative output volume"},
    },
}


def select_variables(tables: VariableTables, data_types: list[DataType]) -> VariableTables:
    """Copy the requested definitions from a complete or archived dictionary.

    A previous export may contain only some tables. Omit absent tables and retain the
    first occurrence of each available table in the requested order.

    Parameters
    ----------
    tables : VariableTables
        Definitions grouped by record type and variable name.
    data_types : list[DataType]
        Requested record types. ALL preserves the order of the source tables.

    Returns
    -------
    VariableTables
        Separate field descriptions that a caller may edit.
    """
    if DataType.ALL in data_types:
        selected = tables
    else:
        selected = {item.value: tables[item.value] for item in data_types if item.value in tables}
    return {
        kind: {name: details.copy() for name, details in fields.items()}
        for kind, fields in selected.items()
    }


class DataDictionary:
    """The variables an export can contain, per data type, with their types and meanings."""

    @classmethod
    def generate(cls, data_types: list[DataType]) -> dict[str, Any]:
        """Return an independent copy of the selected variables, or every type for ALL."""
        return {
            "title": "Fluctara Research Data Dictionary",
            "version": "1.0",
            "generated": _iso(_now()),
            "variables": select_variables(_DATA_DICTIONARY, data_types),
        }

    @classmethod
    def to_csv(cls, data_types: list[DataType]) -> str:
        """Return the dictionary as CSV, commas in descriptions replaced by semicolons."""
        return _dictionary_csv(cls.generate(data_types)["variables"])


def _dictionary_csv(variables: VariableTables) -> str:
    """Render the same variable descriptions that go into the JSON dictionary."""
    output: list[str] = [
        "Data Type,Variable Name,Type,Description",
    ]
    for data_type, fields in variables.items():
        for variable_name, metadata in fields.items():
            row = [
                data_type,
                variable_name,
                metadata.get("type", ""),
                metadata.get("description", "").replace(",", ";"),
            ]
            output.append(",".join(row))
    return "\n".join(output) + "\n"


def write_data_dictionary(
    export_path: Path,
    data_types: list[DataType],
) -> dict[str, Path]:
    """Write JSON and CSV dictionaries and return both paths."""
    dictionary = DataDictionary.generate(data_types)
    json_path = export_path / "data_dictionary.json"
    json_path.write_text(json.dumps(dictionary, indent=2), encoding="utf-8")
    csv_path = export_path / "data_dictionary.csv"
    csv_path.write_text(_dictionary_csv(dictionary["variables"]), encoding="utf-8")
    return {"json": json_path, "csv": csv_path}
