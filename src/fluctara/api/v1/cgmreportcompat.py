# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Report Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v2/cgm-report/* routes.

Mirrors the contract surface of CCW Standalone `cgm_report_export.py`
— CGM (continuous glucose monitor) report generation in HTML / JSON
formats and a status endpoint.

**Caveats (lead first):**
- No CGM device is integrated, so the account has no readings to report on.
  ``GET /generate`` answers 501; earlier versions built the account's report from
  a synthetic diurnal trace labelled ``dexcom_g7``, with recommendations drawn
  from it. Reports come only from readings the caller sends to
  ``POST /generate-from-data``.
- PDF format is intentionally NOT supported in the compat shim
  (standalone gates it on `REPORTLAB_AVAILABLE`); requesting PDF
  falls back to HTML with a `pdf_unavailable` notice.
- Glucose statistics (mean, time-in-range, GMI) are computed from
  the provided readings using textbook formulae but the shim does
  NOT perform clinical validation.
- The HTML report escapes every interpolated value.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from html import escape
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, Response

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.export_accounting import charges_export_unit
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.devices.catalog import DeviceType
from fluctara.devices.provider_integration import (
    ProviderIntegrationUnavailable,
    catalogue_requirement,
)

cgm_report_router = APIRouter(prefix="/api/v2/cgm-report", tags=["cgm-report"])


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _reading_glucose(reading: dict[str, Any]) -> float:
    """Read one reading's glucose value, answering 400 on missing or invalid input.

    ``generate_report_from_data`` accepts a free-form client list of reading
    dicts (``list[dict[str, Any]]`` — Pydantic does not coerce the dict values),
    so a caller can omit ``glucose_mg_dl`` or send a boolean or non-numeric one.
    """
    if "glucose_mg_dl" not in reading:
        raise HTTPException(400, "reading is missing 'glucose_mg_dl'")
    if isinstance(reading["glucose_mg_dl"], bool):
        raise HTTPException(400, "reading 'glucose_mg_dl' must be numeric")
    try:
        glucose = float(reading["glucose_mg_dl"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "reading 'glucose_mg_dl' must be numeric") from exc
    # float() accepts JSON NaN/Infinity without raising; a NaN reading used to
    # sail through the except guard and crash JSON serialisation of the stats.
    if not math.isfinite(glucose):
        raise HTTPException(400, "reading 'glucose_mg_dl' must be finite")
    return glucose


def _reading_timestamp(reading: dict[str, Any]) -> datetime:
    """Parse one reading's ISO-8601 timestamp, answering 400 on missing or invalid input."""
    if "timestamp" not in reading:
        raise HTTPException(400, "reading is missing 'timestamp'")
    try:
        parsed = datetime.fromisoformat(reading["timestamp"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "reading 'timestamp' must be an ISO-8601 datetime") from exc
    # Normalise to UTC-aware so a mix of offset-naive and offset-aware timestamps
    # across readings can still be ordered (max/min in _readings_span_days) without
    # a "can't compare offset-naive and offset-aware datetimes" TypeError → 500;
    # a naive timestamp is taken as UTC.
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def _compute_stats(readings: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute glucose statistics from readings.

    Caller invariant: `readings` is always non-empty — generate_report_from_data
    raises 400 on empty input.
    """
    values = [_reading_glucose(r) for r in readings]
    in_range = sum(1 for v in values if 70.0 <= v <= 180.0)
    mean = sum(values) / len(values)
    return {
        "count": len(values),
        "mean_mg_dl": round(mean, 1),
        "min_mg_dl": round(min(values), 1),
        "max_mg_dl": round(max(values), 1),
        "time_in_range_percent": round(in_range / len(values) * 100.0, 1),
        # Glycaemic management indicator: GMI = 3.31 + 0.02392 * mean
        "gmi_percent": round(3.31 + 0.02392 * mean, 2),
    }


def _build_recommendations(stats: dict[str, Any]) -> list[str]:
    """Return threshold-based notes on the statistics."""
    recs: list[str] = []
    if stats["mean_mg_dl"] >= 154:
        recs.append("Average glucose elevated — review carbohydrate intake")
    if stats["time_in_range_percent"] < 70:
        recs.append("Time-in-range below 70% — consult clinician")
    if stats["max_mg_dl"] > 250:
        recs.append("Hyperglycaemia events detected")
    if stats["min_mg_dl"] < 70:
        recs.append("Hypoglycaemia events detected — adjust dosing or snacks")
    if not recs:
        recs.append("Glucose profile within target ranges — continue plan")
    return recs


def _build_report_payload(readings: list[dict[str, Any]], user_id: str) -> dict[str, Any]:
    """Assemble the report payload, with recommendations, for the supplied readings."""
    stats = _compute_stats(readings)
    return {
        "user_id": user_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "report_period_days": _readings_span_days(readings),
        "statistics": stats,
        "recommendations": _build_recommendations(stats),
    }


def _readings_span_days(readings: list[dict[str, Any]]) -> int:
    """Compute span in days from readings (caller guarantees non-empty)."""
    timestamps = [_reading_timestamp(r) for r in readings]
    return max(1, (max(timestamps) - min(timestamps)).days + 1)


def _render_html(payload: dict[str, Any]) -> str:
    """Render the report as HTML with every interpolated value escaped."""

    def esc(value: object) -> str:
        """Escape one value for HTML text or a quoted attribute."""
        return escape(str(value), quote=True)

    stats = payload["statistics"]
    items = "".join(f"<li>{esc(r)}</li>" for r in payload["recommendations"])
    recs_html = f"<h2>Recommendations</h2><ul>{items}</ul>"
    pdf_notice = ""
    if "pdf_unavailable" in payload:
        pdf_notice = (
            "<p class='pdf-notice' data-pdf-unavailable='true'>"
            f"{esc(payload['pdf_unavailable'])}</p>"
        )
    return (
        "<!DOCTYPE html><html><head><title>CGM Report</title></head><body>"
        f"<h1>CGM Report — {esc(payload['user_id'])}</h1>"
        f"<p>Generated: {esc(payload['generated_at'])}</p>"
        f"<p>Period: {esc(payload['report_period_days'])} day(s)</p>"
        f"{pdf_notice}"
        "<h2>Statistics</h2>"
        f"<ul>"
        f"<li>Count: {esc(stats['count'])}</li>"
        f"<li>Mean: {esc(stats['mean_mg_dl'])} mg/dL</li>"
        f"<li>Time in range: {esc(stats['time_in_range_percent'])}%</li>"
        f"<li>GMI: {esc(stats['gmi_percent'])}%</li>"
        "</ul>"
        f"{recs_html}"
        "</body></html>"
    )


def _build_response(payload: dict[str, Any], requested_format: str) -> Response:
    """Answer JSON, or HTML for html and for the unavailable pdf."""
    fmt = requested_format.lower()
    if fmt == "json":
        return JSONResponse(content=payload)
    if fmt == "pdf":
        # Standalone gates PDF on REPORTLAB_AVAILABLE; the compat shim
        # never has it, so we degrade to HTML with a notice.
        payload = dict(payload)
        payload["pdf_unavailable"] = (
            "PDF rendering is not available in the compat shim; HTML returned."
        )
        return HTMLResponse(content=_render_html(payload))
    return HTMLResponse(content=_render_html(payload))


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@cgm_report_router.get("/generate")
def generate_cgm_report(
    user_id: str = Depends(get_current_user_id),
    format: str = Query("html"),
    days: int = Query(7, ge=1, le=90),
    include_recommendations: bool = Query(True),
) -> Response:
    """Answer 501: no CGM device supplies the account's readings."""
    raise ProviderIntegrationUnavailable(
        "cgm",
        "Reporting on the account's glucose readings",
        "No CGM device is integrated; send readings to /api/v2/cgm-report/generate-from-data. "
        f"{catalogue_requirement(DeviceType.DEXCOM)} "
        f"{catalogue_requirement(DeviceType.FREESTYLE_LIBRE)}",
    )


@cgm_report_router.post("/generate-from-data")
@charges_export_unit("/api/v2/cgm-report/generate-from-data")
def generate_report_from_data(
    readings: list[dict[str, Any]],
    user_id: str = Depends(get_current_user_id),
    format: str = Query("html"),
) -> Response:
    """Render a CGM report from caller-supplied readings; charges one export unit on success.

    Glucose readings need the biometric choice; a refusal charges nothing.
    """
    if not readings:
        raise HTTPException(400, "No readings provided")
    require_biometric_choice(user_id)
    payload = _build_report_payload(readings, user_id)
    return _build_response(payload, format)


@cgm_report_router.get("/status")
def cgm_report_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the supported formats and that reports need supplied readings."""
    return {
        "status": "operational",
        "pdf_available": False,
        "supported_formats": ["html", "json"],
        "version": "1.0.0",
        "account_readings_available": False,
    }
