# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Parameter Catalogue Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v3/parameters/* routes.

Ports the 17 routes exposed by `add_parameter_sync_endpoints.py` in the
CCW standalone application — SCPN parameter catalogue stats, frequency
catalogues, timing, coupling, and quick-access band endpoints.

The catalogue is a canonical in-memory snapshot derived from the SCPN
research parameter set, served deterministically — no external catalogue
file is loaded.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v3/parameters", tags=["parameters"])


# -----------------------------------------------------------------------------
# Canonical catalogue (SCPN-derived)
# -----------------------------------------------------------------------------

BRAINWAVE_BANDS: dict[str, tuple[float, float]] = {
    "delta": (0.5, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 13.0),
    "beta": (13.0, 30.0),
    "gamma": (30.0, 100.0),
}

_EXTENDED_BANDS = {**BRAINWAVE_BANDS, "high_gamma": (60.0, 100.0)}

_FREQUENCY_CATALOGUE: dict[str, dict[str, Any]] = {
    "alpha_peak": {"name": "alpha_peak", "value_hz": 10.0, "band": "alpha", "source": "SCPN"},
    "alpha_iaf": {"name": "alpha_iaf", "value_hz": 10.5, "band": "alpha", "source": "SCPN"},
    "alpha_relax": {"name": "alpha_relax", "value_hz": 8.5, "band": "alpha", "source": "SCPN"},
    "theta_meditation": {
        "name": "theta_meditation",
        "value_hz": 6.0,
        "band": "theta",
        "source": "SCPN",
    },
    "theta_creativity": {
        "name": "theta_creativity",
        "value_hz": 7.0,
        "band": "theta",
        "source": "SCPN",
    },
    "theta_low": {"name": "theta_low", "value_hz": 4.5, "band": "theta", "source": "SCPN"},
    "delta_deep": {"name": "delta_deep", "value_hz": 2.0, "band": "delta", "source": "SCPN"},
    "delta_sleep": {"name": "delta_sleep", "value_hz": 1.5, "band": "delta", "source": "SCPN"},
    "beta_focus": {"name": "beta_focus", "value_hz": 15.0, "band": "beta", "source": "SCPN"},
    "beta_alert": {"name": "beta_alert", "value_hz": 20.0, "band": "beta", "source": "SCPN"},
    "beta_peak": {"name": "beta_peak", "value_hz": 25.0, "band": "beta", "source": "SCPN"},
    "gamma_40hz": {"name": "gamma_40hz", "value_hz": 40.0, "band": "gamma", "source": "SCPN"},
    "gamma_cognition": {
        "name": "gamma_cognition",
        "value_hz": 45.0,
        "band": "gamma",
        "source": "SCPN",
    },
    "gamma_binding": {
        "name": "gamma_binding",
        "value_hz": 35.0,
        "band": "gamma",
        "source": "SCPN",
    },
    "high_gamma_memory": {
        "name": "high_gamma_memory",
        "value_hz": 80.0,
        "band": "high_gamma",
        "source": "SCPN",
    },
}

_CARRIER_FREQUENCIES: list[float] = [100.0, 200.0, 300.0, 400.0, 500.0, 600.0, 800.0, 1000.0]

_TIMING_PARAMETERS: dict[str, float] = {
    "ramp_up_seconds": 30.0,
    "ramp_down_seconds": 30.0,
    "minimum_session_minutes": 10.0,
    "recommended_session_minutes": 25.0,
    "maximum_session_minutes": 120.0,
    "integration_minutes": 5.0,
    "inter_session_rest_hours": 2.0,
}

_SESSION_DURATIONS: dict[str, int] = {
    "quick": 10,
    "standard": 25,
    "deep": 45,
    "extended": 60,
    "research": 90,
}

_COUPLING_PARAMETERS: dict[str, float] = {
    "k_alpha_theta": 0.35,
    "k_alpha_beta": 0.22,
    "k_theta_gamma": 0.55,
    "k_delta_theta": 0.4,
    "k_beta_gamma": 0.3,
    "k_global": 0.4,
}

_KNM_COUPLINGS: dict[str, float] = {
    "k_1_2": 0.8,
    "k_2_3": 0.7,
    "k_3_4": 0.65,
    "k_4_5": 0.6,
    "k_5_6": 0.55,
    "k_6_7": 0.5,
    "k_7_8": 0.45,
}


def summarize_band(band: str, catalogue: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Summarize a band in a full or filtered frequency catalogue.

    Match the catalogue's band label, including the separate high_gamma
    label. Bounds are the lowest and highest observed values in Hz.
    An empty band has no bounds.
    """
    values = sorted(float(row["value_hz"]) for row in catalogue.values() if row["band"] == band)
    return {
        "band": band,
        "frequencies": values,
        "count": len(values),
        "min_hz": values[0] if values else None,
        "max_hz": values[-1] if values else None,
    }


def _entrainment_bands() -> dict[str, list[float]]:
    """Group catalogue values by band and sort each list in ascending order."""
    bands: dict[str, list[float]] = {b: [] for b in _EXTENDED_BANDS}
    for freq in _FREQUENCY_CATALOGUE.values():
        bands[freq["band"]].append(float(freq["value_hz"]))
    return {b: sorted(v) for b, v in bands.items()}


def _stats() -> dict[str, Any]:
    """Count parameter families, including named durations and adjacent layer couplings."""
    freq_count = len(_FREQUENCY_CATALOGUE)
    timing_count = len(_TIMING_PARAMETERS) + len(_SESSION_DURATIONS)
    coupling_count = len(_COUPLING_PARAMETERS) + len(_KNM_COUPLINGS)
    return {
        "total_parameters": freq_count + timing_count + coupling_count,
        "frequency_params": freq_count,
        "timing_params": timing_count,
        "coupling_params": coupling_count,
        "ccw_relevant": freq_count + len(_COUPLING_PARAMETERS),
        "catalogue_path": "(built-in SCPN compat catalogue)",
        "loaded": True,
    }


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/stats")
def get_catalogue_stats() -> dict[str, Any]:
    """Count built-in frequencies, timing settings and couplings, excluding carriers."""
    return _stats()


@router.post("/reload")
def reload_catalogue_endpoint() -> dict[str, Any]:
    """Acknowledge the built-in catalogue and return its counts without reading a file."""
    stats = _stats()
    return {
        "success": True,
        "message": "Catalogue reloaded",
        "stats": {
            "total_parameters": stats["total_parameters"],
            "ccw_relevant": stats["ccw_relevant"],
        },
    }


@router.get("/frequencies")
def get_all_frequencies() -> dict[str, dict[str, Any]]:
    """Return named frequency records with their values in Hz, band labels and sources."""
    return {k: dict(v) for k, v in _FREQUENCY_CATALOGUE.items()}


@router.get("/frequencies/band/{band}")
def get_band_frequencies(band: str) -> dict[str, Any]:
    """List sorted Hz values and bounds for a case-insensitive band, including high_gamma."""
    band_lower = band.lower()
    if band_lower not in _EXTENDED_BANDS:
        raise HTTPException(
            400,
            f"Invalid band. Must be one of: {list(BRAINWAVE_BANDS.keys())}",
        )
    return summarize_band(band_lower, _FREQUENCY_CATALOGUE)


@router.get("/frequencies/entrainment")
def get_entrainment_frequencies() -> dict[str, Any]:
    """Return sorted frequencies by band and the number of entries across all bands."""
    bands = _entrainment_bands()
    total = sum(len(v) for v in bands.values())
    return {"bands": bands, "total_frequencies": total}


@router.get("/frequencies/carriers")
def get_carrier_frequencies() -> dict[str, Any]:
    """List carrier frequencies in Hz and the catalogue's default carrier."""
    return {"carriers": list(_CARRIER_FREQUENCIES), "recommended": 400.0}


@router.get("/timing")
def get_timing_parameters() -> dict[str, float]:
    """Return ramp, session and rest settings in the units named by each key."""
    return dict(_TIMING_PARAMETERS)


@router.get("/timing/sessions")
def get_session_durations() -> dict[str, int]:
    """Return the duration of each named session preset in minutes."""
    return dict(_SESSION_DURATIONS)


@router.get("/coupling")
def get_coupling_parameters() -> dict[str, float]:
    """Return the global coefficient and the coefficients for pairs of bands."""
    return dict(_COUPLING_PARAMETERS)


@router.get("/coupling/knm")
def get_knm_couplings() -> dict[str, float]:
    """Return coupling coefficients for adjacent layer pairs from 1–2 through 7–8."""
    return dict(_KNM_COUPLINGS)


@router.get("/export")
def export_ccw_parameters() -> dict[str, Any]:
    """Export frequency records, timing, band couplings and five standard band ranges."""
    return {
        "frequencies": {k: dict(v) for k, v in _FREQUENCY_CATALOGUE.items()},
        "timing": dict(_TIMING_PARAMETERS),
        "coupling": dict(_COUPLING_PARAMETERS),
        "brainwave_bands": {k: list(v) for k, v in BRAINWAVE_BANDS.items()},
    }


@router.get("/updates")
def get_research_param_updates() -> dict[str, Any]:
    """Return the fixed alpha, gamma, carrier and session defaults."""
    return {
        "alpha_peak_hz": 10.0,
        "gamma_target_hz": 40.0,
        "carrier_recommended_hz": 400.0,
        "session_default_minutes": 25,
    }


# -----------------------------------------------------------------------------
# Quick access routes
# -----------------------------------------------------------------------------


def _band_values_sorted(band: str) -> list[float]:
    """Collect the requested band's catalogue values in ascending Hz order."""
    return sorted(float(f["value_hz"]) for f in _FREQUENCY_CATALOGUE.values() if f["band"] == band)


@router.get("/quick/alpha")
def quick_alpha_frequencies() -> list[float]:
    """List alpha catalogue frequencies in ascending Hz order."""
    return _band_values_sorted("alpha")


@router.get("/quick/theta")
def quick_theta_frequencies() -> list[float]:
    """List theta catalogue frequencies in ascending Hz order."""
    return _band_values_sorted("theta")


@router.get("/quick/gamma")
def quick_gamma_frequencies() -> list[float]:
    """List gamma frequencies in ascending Hz order, excluding high_gamma entries."""
    return _band_values_sorted("gamma")


@router.get("/quick/beta")
def quick_beta_frequencies() -> list[float]:
    """List beta catalogue frequencies in ascending Hz order."""
    return _band_values_sorted("beta")


@router.get("/quick/delta")
def quick_delta_frequencies() -> list[float]:
    """List delta catalogue frequencies in ascending Hz order."""
    return _band_values_sorted("delta")
