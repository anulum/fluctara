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
- Closed-form stub only — there is NO real CGM device integration,
  NO real PDF rendering, NO real glucose analytics. The deterministic
  demo readings follow a synthetic diurnal pattern, NOT real
  patient data.
- PDF format is intentionally NOT supported in the compat shim
  (standalone gates it on `REPORTLAB_AVAILABLE`); requesting PDF
  falls back to HTML with a `pdf_unavailable` notice.
- Glucose statistics (mean, time-in-range, GMI) are computed from
  the provided readings using textbook formulae but the shim does
  NOT perform clinical validation.
- Tests verify SHAPE only — they do NOT verify clinical correctness.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, Response

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.export_accounting import charges_export_unit

cgm_report_router = APIRouter(prefix="/api/v2/cgm-report", tags=["cgm-report"])


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _generate_demo_readings(days: int) -> list[dict[str, Any]]:
    """Deterministic synthetic CGM trace — NOT real patient data."""
    readings: list[dict[str, Any]] = []
    now = datetime.now(UTC)
    samples = days * 24 * 12  # 12 readings per hour
    for i in range(samples):
        ts = now - timedelta(minutes=i * 5)
        hour = ts.hour
        # Diurnal baseline: lower at night, higher around meals.
        if 6 <= hour <= 8:
            base = 140.0
        elif 12 <= hour <= 14:
            base = 160.0
        elif 18 <= hour <= 20:
            base = 150.0
        elif hour <= 5:
            base = 100.0
        else:
            base = 115.0
        # Smooth deterministic perturbation (no random noise so the
        # response is reproducible across calls in the test fixture).
        glucose = base + 10.0 * math.sin(i * 0.07)
        readings.append(
            {
                "timestamp": ts.isoformat(),
                "glucose_mg_dl": round(max(50.0, min(350.0, glucose)), 1),
                "provider": "dexcom_g7",
            }
        )
    return readings


def _reading_glucose(reading: dict[str, Any]) -> float:
    """Read one reading's glucose value, answering 400 on a missing or
    non-numeric value.

    ``generate_report_from_data`` accepts a free-form client list of reading
    dicts (``list[dict[str, Any]]`` — Pydantic does not coerce the dict values),
    so a caller can omit ``glucose_mg_dl`` or send a non-numeric one; the demo
    trace always carries a clean float, so this leaves that path unchanged.
    """
    if "glucose_mg_dl" not in reading:
        raise HTTPException(400, "reading is missing 'glucose_mg_dl'")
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
    """Parse one reading's ISO-8601 timestamp, answering 400 on a missing or
    malformed value (the demo trace always carries a valid ISO string)."""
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

    Caller invariant: `readings` is always non-empty — generate_cgm_report
    synthesises ≥288 readings and generate_report_from_data raises 400
    on empty input.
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


def _build_report_payload(
    readings: list[dict[str, Any]],
    user_id: str,
    include_recommendations: bool,
) -> dict[str, Any]:
    stats = _compute_stats(readings)
    payload: dict[str, Any] = {
        "user_id": user_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "report_period_days": _readings_span_days(readings),
        "statistics": stats,
    }
    if include_recommendations:
        payload["recommendations"] = _build_recommendations(stats)
    return payload


def _readings_span_days(readings: list[dict[str, Any]]) -> int:
    """Compute span in days from readings (caller guarantees non-empty)."""
    timestamps = [_reading_timestamp(r) for r in readings]
    return max(1, (max(timestamps) - min(timestamps)).days + 1)


def _render_html(payload: dict[str, Any]) -> str:
    stats = payload["statistics"]
    recs_html = ""
    if "recommendations" in payload:
        items = "".join(f"<li>{r}</li>" for r in payload["recommendations"])
        recs_html = f"<h2>Recommendations</h2><ul>{items}</ul>"
    pdf_notice = ""
    if "pdf_unavailable" in payload:
        pdf_notice = (
            f"<p class='pdf-notice' data-pdf-unavailable='true'>{payload['pdf_unavailable']}</p>"
        )
    return (
        "<!DOCTYPE html><html><head><title>CGM Report</title></head><body>"
        f"<h1>CGM Report — {payload['user_id']}</h1>"
        f"<p>Generated: {payload['generated_at']}</p>"
        f"<p>Period: {payload['report_period_days']} day(s)</p>"
        f"{pdf_notice}"
        "<h2>Statistics</h2>"
        f"<ul>"
        f"<li>Count: {stats['count']}</li>"
        f"<li>Mean: {stats['mean_mg_dl']} mg/dL</li>"
        f"<li>Time in range: {stats['time_in_range_percent']}%</li>"
        f"<li>GMI: {stats['gmi_percent']}%</li>"
        "</ul>"
        f"{recs_html}"
        "</body></html>"
    )


def _build_response(payload: dict[str, Any], requested_format: str) -> Response:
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
    readings = _generate_demo_readings(days)
    payload = _build_report_payload(readings, user_id, include_recommendations)
    return _build_response(payload, format)


@cgm_report_router.post("/generate-from-data")
@charges_export_unit("/api/v2/cgm-report/generate-from-data")
def generate_report_from_data(
    readings: list[dict[str, Any]],
    user_id: str = Depends(get_current_user_id),
    format: str = Query("html"),
) -> Response:
    """Render a CGM report from caller-supplied readings; charges one export unit on success."""
    if not readings:
        raise HTTPException(400, "No readings provided")
    payload = _build_report_payload(readings, user_id, include_recommendations=True)
    return _build_response(payload, format)


@cgm_report_router.get("/status")
def cgm_report_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {
        "status": "operational",
        "pdf_available": False,
        "supported_formats": ["html", "json"],
        "version": "1.0.0",
    }
