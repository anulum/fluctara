# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Export
"""Research data export: CSV, JSON, HDF5 format converters."""

from __future__ import annotations

import csv
import importlib
import io
import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ExportFormat(StrEnum):
    """A research export format; HDF5 needs ``h5py`` and falls back to JSON without it."""

    CSV = "csv"
    JSON = "json"
    HDF5 = "hdf5"


@dataclass
class ExportResult:
    """An export: its format, record count, size in bytes, the content and a file name."""

    format: str
    record_count: int
    byte_size: int
    content: bytes
    filename: str


class ResearchExporter:
    """Converts study data records to portable research formats."""

    def export(
        self,
        records: list[dict[str, Any]],
        fmt: str = "csv",
        study_id: str = "unknown",
        metric: str | None = None,
    ) -> ExportResult:
        """Export the records (of one metric if given) as CSV (any unknown format), JSON or HDF5.

        CSV takes its columns from the first record, so a later record with another key raises
        ``ValueError``; HDF5 writes ``.h5.json`` JSON when ``h5py`` is missing.
        """
        if metric:
            records = [r for r in records if r.get("metric") == metric]

        if fmt == "hdf5":
            return self._to_hdf5(records, study_id)
        if fmt == "json":
            return self._to_json(records, study_id)
        return self._to_csv(records, study_id)

    def _to_csv(self, records: list[dict[str, Any]], study_id: str) -> ExportResult:
        if not records:
            content = b""
            return ExportResult("csv", 0, 0, content, f"{study_id}.csv")

        buf = io.StringIO()
        fields = list(records[0].keys())
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        for row in records:
            writer.writerow(row)

        data = buf.getvalue().encode("utf-8")
        return ExportResult("csv", len(records), len(data), data, f"{study_id}.csv")

    def _to_json(self, records: list[dict[str, Any]], study_id: str) -> ExportResult:
        payload = {
            "study_id": study_id,
            "record_count": len(records),
            "data": records,
        }
        data = json.dumps(payload, indent=2, default=str).encode("utf-8")
        return ExportResult("json", len(records), len(data), data, f"{study_id}.json")

    def _to_hdf5(self, records: list[dict[str, Any]], study_id: str) -> ExportResult:
        try:
            import h5py
            import numpy as np
        except ImportError:
            return self._to_hdf5_fallback(records, study_id)

        buf = io.BytesIO()
        with h5py.File(buf, "w") as f:
            grp = f.create_group(study_id)
            grp.attrs["record_count"] = len(records)

            if records:
                # Separate numeric and string columns
                for key in records[0]:
                    values = [r.get(key) for r in records]
                    if all(isinstance(v, (int, float)) for v in values if v is not None):
                        arr = np.array([v if v is not None else float("nan") for v in values])
                        grp.create_dataset(key, data=arr)
                    else:
                        str_vals = [str(v) if v is not None else "" for v in values]
                        dt = h5py.string_dtype()
                        grp.create_dataset(key, data=str_vals, dtype=dt)

        data = buf.getvalue()
        return ExportResult("hdf5", len(records), len(data), data, f"{study_id}.h5")

    def _to_hdf5_fallback(self, records: list[dict[str, Any]], study_id: str) -> ExportResult:
        """Fallback when h5py is not installed — exports as JSON with .h5.json extension."""
        result = self._to_json(records, study_id)
        return ExportResult(
            "hdf5_fallback",
            result.record_count,
            result.byte_size,
            result.content,
            f"{study_id}.h5.json",
        )

    def available_formats(self) -> list[str]:
        """List formats supported by the installed optional HDF5 runtime.

        Returns
        -------
        list of str
            CSV and JSON, followed by HDF5 when ``h5py`` imports successfully
            or the labelled JSON fallback when its import raises ``ImportError``.
        """
        fmts = ["csv", "json"]
        try:
            importlib.import_module("h5py")

            fmts.append("hdf5")
        except ImportError:
            fmts.append("hdf5_fallback")
        return fmts
