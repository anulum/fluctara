# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HRV Extras
"""Standalone-compatible HRV scan and adjustment routes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

if TYPE_CHECKING:
    from fluctara.spaceweather.hrv_correlation import HRVGeomagReport

router = APIRouter(prefix="/api/v1/hrv", tags=["hrv"])


class HRVPairInput(BaseModel):
    kp_index: float = Field(..., ge=0.0, le=9.0)
    rmssd_ms: float = Field(..., ge=0.0, le=300.0)
    sdnn_ms: float | None = Field(None, ge=0.0, le=300.0)
    lf_hf_ratio: float | None = Field(None, ge=0.0, le=20.0)
    timestamp: float | None = Field(None, ge=0.0)


class HRVScanRequest(BaseModel):
    samples: list[HRVPairInput] = Field(..., min_length=3)


class HRVAdjustRequest(BaseModel):
    samples: list[HRVPairInput] = Field(..., min_length=3)
    solar_wind_speed: float = Field(400.0, ge=0.0, le=1500.0)


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _report_payload(report: HRVGeomagReport) -> dict[str, Any]:
    payload = asdict(report)
    payload["correlations"] = [asdict(c) for c in report.correlations]
    return payload


def _build_report(samples: list[HRVPairInput], user_id: str) -> dict[str, Any]:
    from fluctara.spaceweather.hrv_correlation import (
        GeomagSample,
        HRVGeomagCorrelator,
        HRVSample,
    )

    correlator = HRVGeomagCorrelator()
    for index, sample in enumerate(samples):
        timestamp = float(sample.timestamp if sample.timestamp is not None else index)
        correlator.add_hrv(
            user_id,
            HRVSample(
                rmssd=sample.rmssd_ms,
                sdnn=sample.sdnn_ms if sample.sdnn_ms is not None else sample.rmssd_ms,
                lf_hf_ratio=sample.lf_hf_ratio if sample.lf_hf_ratio is not None else 1.0,
                timestamp=timestamp,
            ),
        )
        correlator.add_geomag(
            GeomagSample(
                kp=sample.kp_index,
                schumann_hz=7.83,
                cosmic_ray_flux=max(0.0, min(1.0, sample.kp_index / 9.0)),
                timestamp=timestamp,
            )
        )

    report = correlator.analyze(user_id)
    if report is None:
        raise HTTPException(status_code=422, detail="At least three aligned samples are required")
    return _report_payload(report)


def _recommendation(report: dict[str, Any], solar_wind_speed: float) -> dict[str, Any]:
    correlations = {c["metric_pair"]: c for c in report["correlations"]}
    rmssd_corr = correlations.get("rmssd_vs_kp", {})
    mean_rmssd = report["mean_rmssd"]
    mean_kp = report["mean_kp"]

    if mean_kp >= 5 or rmssd_corr.get("pearson_r", 0.0) < -0.3:
        protocol = "calming_alpha"
        adjustment = "reduce carrier intensity and shift towards alpha pacing"
    elif mean_rmssd < 20:
        protocol = "parasympathetic_recovery"
        adjustment = "slow the breathing cadence and extend exhale"
    elif solar_wind_speed > 600:
        protocol = "grounding"
        adjustment = "use lower intensity and shorter exposure windows"
    else:
        protocol = "balanced"
        adjustment = "maintain the current programme"

    if mean_kp >= 7:
        severity = "alert"
    elif mean_kp >= 5 or solar_wind_speed > 600:
        severity = "warning"
    else:
        severity = "info"

    return {
        "recommended_protocol": protocol,
        "adjustment": adjustment,
        "severity": severity,
        "mean_kp": mean_kp,
        "mean_rmssd": mean_rmssd,
        "solar_wind_speed": solar_wind_speed,
        "alerts": [
            {
                "severity": severity,
                "message": (
                    "Elevated geomagnetic activity"
                    if severity != "info"
                    else "Geomagnetic conditions quiet"
                ),
            }
        ],
    }


@router.post("/scan")
def scan_hrv(
    request: HRVScanRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    report = _build_report(request.samples, user_id)
    return {
        "user_id": user_id,
        "sample_count": len(request.samples),
        "report": report,
    }


@router.post("/adjust")
def adjust_hrv(
    request: HRVAdjustRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    report = _build_report(request.samples, user_id)
    recommendation = _recommendation(report, request.solar_wind_speed)
    recommendation["generated_at"] = datetime.now(UTC).isoformat()
    recommendation["user_id"] = user_id
    recommendation["report"] = report
    return recommendation
