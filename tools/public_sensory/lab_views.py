# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Loop simulator and cranial schematic builders for /sensory/
"""Build loop simulator parameter bounds and cranial/auricular view payloads."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from fluctara.devices.sensor_projector import (
    MIN_ACTIVE_QUALITY,
    TIER1_MAX_PHASE_UNCERTAINTY_RAD,
)
from tools.public_sensory.lab_catalog import (
    A2DP_LATENCY_MS,
    QUALITY_ADMIT_THRESHOLD,
    SIMULATOR_DISCLAIMER,
    TIER1_MAX_LATENCY_MS,
    WIRED_LATENCY_MS,
)


def build_simulator_routes(
    loops: Sequence[Mapping[str, object]],
) -> dict[str, dict[str, object]]:
    """Project each pathway to the simulator's transport and latency policy."""
    per_loop: dict[str, dict[str, object]] = {}
    for loop in loops:
        loop_id = str(loop["id"])
        tier = str(loop.get("routing_tier", "tier2_macro_control"))
        max_lat = loop.get("max_latency_ms")
        per_loop[loop_id] = {
            "id": loop_id,
            "name": str(loop["name"]),
            "routing_tier": tier,
            "max_latency_ms": max_lat,
            "refuses_a2dp": tier == "tier1_sub_cycle_phase_lock",
        }
    return per_loop


def build_loop_simulator_payload(
    loops: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    """Build parameter bounds and deterministic trust-gate rules for the loop simulator."""
    return {
        "disclaimer": SIMULATOR_DISCLAIMER,
        "quality_admit_threshold": QUALITY_ADMIT_THRESHOLD,
        "min_active_quality": MIN_ACTIVE_QUALITY,
        "tier1_max_phase_uncertainty_rad": round(TIER1_MAX_PHASE_UNCERTAINTY_RAD, 4),
        "tier1_max_latency_ms": TIER1_MAX_LATENCY_MS,
        "wired_latency_ms": WIRED_LATENCY_MS,
        "a2dp_latency_ms": A2DP_LATENCY_MS,
        "controls": {
            "breath_bpm": {
                "min": 4.0,
                "max": 12.0,
                "step": 0.5,
                "default": 6.0,
                "unit": "breaths/min",
            },
            "signal_quality": {
                "min": 0.0,
                "max": 1.0,
                "step": 0.05,
                "default": 0.90,
            },
            "noise_level": {
                "min": 0.0,
                "max": 0.80,
                "step": 0.05,
                "default": 0.10,
            },
        },
        "loops": build_simulator_routes(loops),
    }


def build_cranial_views_payload() -> dict[str, object]:
    """Build prefrontal fNIRS optode, auricular in-ear EEG, and impedance map payloads."""
    return {
        "modes": [
            {"id": "eeg_10_20", "label": "10–20 Scalp EEG"},
            {"id": "fnirs_optodes", "label": "Prefrontal fNIRS Optodes"},
            {"id": "in_ear_eeg", "label": "Auricular / In-Ear EEG"},
        ],
        "fnirs_optodes": {
            "title": "Prefrontal fNIRS Optode Geometry",
            "status": "planned",
            "status_label": "Planned · no live fNIRS input from Mendi or Muse S Athena",
            "wavelengths_nm": [730, 850],
            "long_separation_mm": 30,
            "short_separation_mm": 8,
            "sources": [
                {"id": "S1", "x": 116, "y": 58, "role": "730/850 nm LED source (left Fp1)"},
                {"id": "S2", "x": 164, "y": 58, "role": "730/850 nm LED source (right Fp2)"},
            ],
            "detectors": [
                {
                    "id": "PD1",
                    "x": 86,
                    "y": 72,
                    "short": False,
                    "role": "Long photodiode (AF7, 30mm)",
                },
                {
                    "id": "PD2",
                    "x": 140,
                    "y": 50,
                    "short": False,
                    "role": "Long photodiode (Fpz, 28mm)",
                },
                {
                    "id": "PD3",
                    "x": 194,
                    "y": 72,
                    "short": False,
                    "role": "Long photodiode (AF8, 30mm)",
                },
                {
                    "id": "SS1",
                    "x": 126,
                    "y": 64,
                    "short": True,
                    "role": "Short-separation scalp regression (8 mm)",
                },
            ],
            "arcs": [
                {"from": "S1", "to": "PD1", "short": False, "label": "Left lateral PFC (~14 mm)"},
                {"from": "S1", "to": "PD2", "short": False, "label": "Left medial PFC (~14 mm)"},
                {"from": "S2", "to": "PD2", "short": False, "label": "Right medial PFC (~14 mm)"},
                {"from": "S2", "to": "PD3", "short": False, "label": "Right lateral PFC (~14 mm)"},
                {"from": "S1", "to": "SS1", "short": True, "label": "Superficial scalp regression"},
            ],
            "summary": (
                "Continuous-wave prefrontal fNIRS pairs dual-wavelength near-infrared LEDs "
                "(730–760 nm and 850 nm) with photodiode detectors ~28–30 mm apart so photon "
                "banana paths reach superficial cortex (~12–15 mm), alongside an 8 mm short-"
                "separation channel to regress scalp blood-flow artefact."
            ),
            "citations": [
                (
                    "Scholkmann et al. (2014), A review on continuous wave functional near-"
                    "infrared spectroscopy and imaging instrumentation and methodology, "
                    "NeuroImage 85:6–27, DOI 10.1016/j.neuroimage.2013.05.004."
                ),
                (
                    "Brigadoi & Cooper (2015), How short is short? Optimum source-detector "
                    "distance for short-separation channels in fNIRS, Neurophotonics "
                    "2(2):025005, DOI 10.1117/1.NPh.2.2.025005."
                ),
            ],
        },
        "in_ear_eeg": {
            "title": "Auricular & In-Ear EEG Geometry",
            "status": "planned",
            "status_label": "Planned · local LSL research pathway (sensing only; zero taVNS)",
            "electrodes": [
                {
                    "id": "EL1",
                    "x": 44,
                    "y": 134,
                    "side": "L",
                    "kind": "canal",
                    "role": "Left canal",
                },
                {
                    "id": "EL2",
                    "x": 44,
                    "y": 154,
                    "side": "L",
                    "kind": "canal",
                    "role": "Left concha",
                },
                {"id": "M1", "x": 28, "y": 176, "side": "L", "kind": "ref", "role": "Left mastoid"},
                {
                    "id": "ER1",
                    "x": 236,
                    "y": 134,
                    "side": "R",
                    "kind": "canal",
                    "role": "Right canal",
                },
                {
                    "id": "ER2",
                    "x": 236,
                    "y": 154,
                    "side": "R",
                    "kind": "canal",
                    "role": "Right concha",
                },
                {
                    "id": "M2",
                    "x": 252,
                    "y": 176,
                    "side": "R",
                    "kind": "ref",
                    "role": "Right mastoid",
                },
            ],
            "summary": (
                "Dry viscoelastic earpieces seat passive sensing contacts inside the outer "
                "ear canal and concha referenced to ipsilateral or cross-ear mastoids. "
                "Amplitude is ~10–20 dB lower than vertex scalp EEG, with reliable alpha "
                "(8–12 Hz) and auditory steady-state SNR when jaw EMG is quiet."
            ),
            "citations": [
                (
                    "Looney et al. (2012), The In-the-Ear Recording Concept: User-Centered "
                    "and Wearable Brain Monitoring, IEEE Pulse 3(6):32–42, "
                    "DOI 10.1109/MPUL.2012.2216717."
                ),
                (
                    "Kidmose et al. (2013), A Study of Evoked Potentials From Ear-EEG, "
                    "IEEE Trans. Biomed. Eng. 60(10):2824–2830, "
                    "DOI 10.1109/TBME.2013.2264956."
                ),
            ],
        },
        "impedance_presets": [
            {
                "id": "off",
                "label": "Montage layout",
                "range_kohm": "—",
                "gate_outcome": "Layout reference only",
                "summary": "Displays canonical active and reference electrode sites.",
            },
            {
                "id": "good",
                "label": "Good (<5 kΩ)",
                "range_kohm": "2.4–4.6 kΩ",
                "gate_outcome": "ADMIT · simulated low contact impedance",
                "summary": (
                    "The example shows similar low contact impedances. This alone does "
                    "not establish phase accuracy or rule out 50/60 Hz interference."
                ),
            },
            {
                "id": "marginal",
                "label": "Marginal (5–20 kΩ)",
                "range_kohm": "6.5–18.2 kΩ",
                "gate_outcome": "HOLD / DEGRADED · elevated parietal impedance",
                "summary": (
                    "Dry-hair parietal or lateral electrodes sit between 5 and 20 kΩ; "
                    "re-seating comb/saline contacts lowers mains interference."
                ),
            },
            {
                "id": "leadoff",
                "label": "Lead-off (>20 kΩ)",
                "range_kohm": ">50 kΩ (open)",
                "gate_outcome": "REFUSED · simulated loss of contact",
                "summary": (
                    "This example shows a disconnected electrode above 20 kΩ. The "
                    "impedance display does not measure signal quality or control audio."
                ),
            },
        ],
        "impedance_citation": (
            "Kappenman & Luck (2010), The effects of electrode impedance on data quality "
            "and statistical significance in ERP recordings, Psychophysiology "
            "47(5):888–904, DOI 10.1111/j.1469-8986.2010.01009.x."
        ),
    }
