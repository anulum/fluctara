# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Interactive sensory laboratory data and validation for /sensory/
"""Build and validate the interactive laboratory payload for ``/sensory/``.

This module supplies structured, truthful data for five interactive capabilities
mounted progressively on ``/sensory/`` without expanding the static HTML byte
budget:

1. Synthetic closed-loop simulator parameters and fail-closed trust-gate rules.
2. Expanded cranial and auricular schematics (prefrontal fNIRS optodes, in-ear
   EEG geometry, and 10–20 electrode impedance overlays).
3. Data-driven hardware bench qualification dossiers synced with
   ``QUALIFICATION_RECORDS`` and ``fluctara.measure-qualification.v1``.
4. Multi-sensor rig configurator presets, compatibility rules, and BIDS v1.9.0 /
   LSL channel manifest metadata.
5. Primary-source cited somatic mechanoreceptor frequency bands and fail-closed
   physiological and regulatory safety supervisor boundaries.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.contracts.measure_qualification import MEASURE_QUALIFICATION_SCHEMA_V1
from fluctara.devices.catalog import (
    DeviceCategory,
    DeviceInfo,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.sensor_projector import (
    MIN_ACTIVE_QUALITY,
    TIER1_MAX_PHASE_UNCERTAINTY_RAD,
)
from tools.public_sensory_content import (
    QUALIFICATION_RECORDS,
    TRANSPORT_LABELS,
    QualificationRecord,
)
from tools.public_sensory_guide import TRANSPORT_PLATFORMS, resolve_qualification

LAB_SCHEMA_VERSION: Final[str] = "fluctara.sensory-lab.v1"
SHA256_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")

QUALITY_ADMIT_THRESHOLD: Final[float] = 0.55
TIER1_MAX_LATENCY_MS: Final[int] = 40
WIRED_LATENCY_MS: Final[int] = 14
A2DP_LATENCY_MS: Final[int] = 180

_SIMULATOR_DISCLAIMER: Final[str] = (
    "Synthetic browser model — illustrates SensorProjector and ControlTrustGate "
    "behaviour; not live physiological measurement."
)

#: Prespecified hardware bench acceptance targets by device category.
_BENCH_GATES_BY_CATEGORY: Final[Mapping[str, Mapping[str, object]]] = {
    DeviceCategory.EEG.value: {
        "latency_p99_max_ms": 40.0,
        "jitter_max_ms": 2.0,
        "packet_loss_max_pct": 0.1,
        "sample_rate_drift_max_ppm": 250,
        "target_tier": "Tier 1 sub-cycle phase lock (<40 ms)",
    },
    DeviceCategory.HR.value: {
        "latency_p99_max_ms": 150.0,
        "jitter_max_ms": 5.0,
        "packet_loss_max_pct": 0.5,
        "sample_rate_drift_max_ppm": 500,
        "target_tier": "Tier 1 RSA / Tier 2 macro control",
    },
    DeviceCategory.BIOFEEDBACK.value: {
        "latency_p99_max_ms": 150.0,
        "jitter_max_ms": 8.0,
        "packet_loss_max_pct": 0.5,
        "sample_rate_drift_max_ppm": 500,
        "target_tier": "Tier 2 autonomic & breath pacing",
    },
    DeviceCategory.FNIRS.value: {
        "latency_p99_max_ms": 250.0,
        "jitter_max_ms": 15.0,
        "packet_loss_max_pct": 1.0,
        "sample_rate_drift_max_ppm": 1000,
        "target_tier": "Tier 2 slow haemodynamic context",
    },
    DeviceCategory.WEARABLE.value: {
        "latency_p99_max_ms": 500.0,
        "jitter_max_ms": 25.0,
        "packet_loss_max_pct": 1.0,
        "sample_rate_drift_max_ppm": 1000,
        "target_tier": "Tier 2 recovery & session context",
    },
    DeviceCategory.METABOLIC.value: {
        "latency_p99_max_ms": 5000.0,
        "jitter_max_ms": 100.0,
        "packet_loss_max_pct": 2.0,
        "sample_rate_drift_max_ppm": 2000,
        "target_tier": "Slow session metadata only",
    },
    DeviceCategory.HAPTIC.value: {
        "latency_p99_max_ms": 40.0,
        "jitter_max_ms": 3.0,
        "packet_loss_max_pct": 0.1,
        "sample_rate_drift_max_ppm": 250,
        "target_tier": "Tier 1 somatic actuation (<40 ms)",
    },
}

_RIG_CATALOG_DEVICES: Final[tuple[DeviceType, ...]] = (
    DeviceType.POLAR_H10,
    DeviceType.POLAR_VERITY,
    DeviceType.GENERIC_BLE_HR,
    DeviceType.MUSE_2,
    DeviceType.MUSE_S,
    DeviceType.NEUROSITY_CROWN,
    DeviceType.OPENBCI_GANGLION,
    DeviceType.OPENBCI_CYTON,
    DeviceType.OPENBCI_CYTON_DAISY,
    DeviceType.EMOTIBIT,
    DeviceType.LSL_STREAM,
    DeviceType.MENDI_FNIRS,
    DeviceType.OURA_RING,
    DeviceType.APOLLO_NEURO,
)


@dataclass(frozen=True)
class RuntimeRigComponent:
    """One non-catalogue runtime actuator or input component for the rig builder."""

    id: str
    label: str
    role: str
    site_id: str
    site_label: str
    public_status: str
    transports: tuple[str, ...]
    platforms: tuple[str, ...]
    bids_file: str
    a2dp_wireless: bool = False

    def to_dict(self) -> dict[str, object]:
        """Serialise one runtime rig component into the lab snapshot."""

        return {
            "id": self.id,
            "label": self.label,
            "source": "runtime",
            "role": self.role,
            "site_ids": [self.site_id],
            "site_labels": [self.site_label],
            "public_status": self.public_status,
            "transports": list(self.transports),
            "platforms": list(self.platforms),
            "bids_file": self.bids_file,
            "a2dp_wireless": self.a2dp_wireless,
        }


_RUNTIME_RIG_COMPONENTS: Final[tuple[RuntimeRigComponent, ...]] = (
    RuntimeRigComponent(
        id="ears_wired_dac",
        label="Wired Headphones / USB-DAC (Ch 1–2)",
        role="audio_wired",
        site_id="ears-audio",
        site_label="Ears (Binaural / Acoustic)",
        public_status="works_today",
        transports=("Web Audio API (wired stereo)",),
        platforms=("Any modern browser",),
        bids_file="sub-01_ses-01_task-fluctara_events.tsv",
    ),
    RuntimeRigComponent(
        id="ears_bt_a2dp",
        label="Bluetooth A2DP Wireless Headphones",
        role="audio_bt_a2dp",
        site_id="ears-audio",
        site_label="Ears (Binaural / Acoustic)",
        public_status="works_today",
        transports=("Bluetooth A2DP (~180 ms wireless)",),
        platforms=("Any OS audio stack",),
        bids_file="sub-01_ses-01_task-fluctara_events.tsv",
        a2dp_wireless=True,
    ),
    RuntimeRigComponent(
        id="tactile_4ch",
        label="4-Ch Audio-Coupled Tactile Transducer (Ch 3–4)",
        role="tactile_output",
        site_id="body-tactile",
        site_label="Chest / Dorsal Spine Tactile",
        public_status="works_today",
        transports=("Web Audio API (discrete Ch 3–4)",),
        platforms=("Desktop multi-channel DAC",),
        bids_file="sub-01_ses-01_task-fluctara_events.tsv",
    ),
    RuntimeRigComponent(
        id="resp_belt_serial",
        label="WebSerial Respiration Belt",
        role="breath_input",
        site_id="chest-breath",
        site_label="Chest / Costal Margin Breath",
        public_status="works_today",
        transports=("Web Serial",),
        platforms=("Chromium desktop", "Firefox desktop (151+)"),
        bids_file="sub-01_ses-01_task-fluctara_recording-resp_physio.tsv.gz",
    ),
    RuntimeRigComponent(
        id="screen_visual",
        label="Screen Visual Pacer (<= 85% brightness)",
        role="visual_output",
        site_id="eyes-visual",
        site_label="Eyes (Visual Pacer)",
        public_status="works_today",
        transports=("Canvas / WebGL (ITU-R BT.1702-3)",),
        platforms=("Any modern browser",),
        bids_file="sub-01_ses-01_task-fluctara_events.tsv",
    ),
)

_RIG_PRESETS: Final[tuple[Mapping[str, object], ...]] = (
    {
        "id": "home_hrv",
        "label": "Home HRV & Breath Rig",
        "summary": (
            "Chest ECG strap, respiration belt, wired headphones, tactile stem, visual pacer."
        ),
        "items": [
            "polar_h10",
            "resp_belt_serial",
            "ears_wired_dac",
            "tactile_4ch",
            "screen_visual",
        ],
    },
    {
        "id": "tier1_eeg",
        "label": "Tier-1 EEG Phase-Lock Rig",
        "summary": (
            "8-channel research EEG board paired with wired low-latency headphones (<40 ms)."
        ),
        "items": ["openbci_cyton", "ears_wired_dac"],
    },
    {
        "id": "multimodal_bids",
        "label": "Multimodal BIDS Lab Rig",
        "summary": (
            "16-channel EEG, Polar H10 ECG, EmotiBit EDA/PPG, wired audio, and tactile stem."
        ),
        "items": [
            "openbci_cyton_daisy",
            "polar_h10",
            "emotibit",
            "ears_wired_dac",
            "tactile_4ch",
        ],
    },
)

_MECHANORECEPTORS: Final[tuple[Mapping[str, object], ...]] = (
    {
        "id": "interoceptive_01hz",
        "name": "C-tactile & Interoceptive Envelope",
        "band_hz": "0.05–0.20 Hz",
        "peak_hz": "0.10 Hz (6 breaths/min)",
        "site_id": "body-tactile",
        "zones": "Sternum, ribcage, and dorsal paraspinal trunk",
        "role": (
            "Slow autonomic breath-pacing envelope aligned with baroreflex and "
            "respiratory sinus arrhythmia resonance rather than fast skin flutter."
        ),
        "citation": (
            "Löken et al. (2009), Coding of pleasant touch by unmyelinated afferents in "
            "humans, Nature Neuroscience 12(5):547–548, DOI 10.1038/nn.2312."
        ),
    },
    {
        "id": "merkel_sa1",
        "name": "Merkel Discs (SA1)",
        "band_hz": "0.4–10 Hz",
        "peak_hz": "2–5 Hz sustained contact",
        "site_id": "hands-haptics",
        "zones": "Glabrous fingertips, palms, and high-acuity skin edges",
        "role": (
            "Slowly adapting pressure and spatial edge encoding used for gentle ramp "
            "onsets and distinct phase-boundary touch cues."
        ),
        "citation": (
            "Johansson & Vallbo (1983), Tactile sensory coding in the glabrous skin of "
            "the human hand, Trends Neurosci. 6:27–32, DOI 10.1016/0166-2236(83)90011-5."
        ),
    },
    {
        "id": "meissner_ra1",
        "name": "Meissner Corpuscles (RA1)",
        "band_hz": "10–60 Hz",
        "peak_hz": "30–50 Hz cutaneous flutter (incl. 40 Hz stem)",
        "site_id": "hands-haptics",
        "zones": "Palms, fingertips, wrists, and inner forearm",
        "role": (
            "Rapidly adapting flutter receptors sensitive to low-frequency vibrotactile "
            "pulses and the 40 Hz audio-coupled somatic stem."
        ),
        "citation": (
            "Bolanowski et al. (1988), Four channels mediate the mechanical aspects of "
            "touch, J. Acoust. Soc. Am. 84(5):1680–1694, DOI 10.1121/1.397184."
        ),
    },
    {
        "id": "pacinian_pc",
        "name": "Pacinian Corpuscles (PC / RA2)",
        "band_hz": "60–300 Hz",
        "peak_hz": "200–250 Hz deep vibration",
        "site_id": "body-tactile",
        "zones": "Deep dermis over sternum, costal margin, dorsal spine, and palms",
        "role": (
            "Broad receptive-field vibration sensors that register smooth sub-audible "
            "and acoustic transducer harmonics across torso cushions and backrests."
        ),
        "citation": (
            "Bolanowski et al. (1988), J. Acoust. Soc. Am. 84(5):1680–1694, "
            "DOI 10.1121/1.397184; Kandel et al. (2021), Principles of Neural Science."
        ),
    },
)

_SAFETY_BOUNDARIES: Final[tuple[Mapping[str, object], ...]] = (
    {
        "id": "audio_r128_ceiling",
        "title": "Audio Loudness & True-Peak Ceiling",
        "site_id": "ears-audio",
        "limit": "EBU R128 loudness · -1.0 dBTP true-peak · 12 ms de-click ramps",
        "mechanism": (
            "Acoustic carriers and phase-locked bursts pass through a bounded limiter "
            "with raised-cosine onset and offset ramps to prevent clipping transients."
        ),
    },
    {
        "id": "tactile_safe_zero",
        "title": "Tactile & WebHID Fail-Closed Safe-Zero",
        "site_id": "body-tactile",
        "limit": "-12 dBFS hard ceiling · 4/4 somatic screen · instant neutral zero",
        "mechanism": (
            "Disjoint Ch 3–4 tactile stems and WebHID actuators require all four "
            "per-session contraindication checks and drop to neutral zero on blur, "
            "pause, or pagehide."
        ),
    },
    {
        "id": "visual_photosensitivity",
        "title": "Visual Photosensitivity & Brightness Gate",
        "site_id": "eyes-visual",
        "limit": f"Max brightness {int(MAXIMUM_VISUAL_BRIGHTNESS * 100)}% (0.85) · <3 Hz flash cap",
        "mechanism": (
            "Visual pacing enforces MAXIMUM_VISUAL_BRIGHTNESS from build-to-order "
            "contracts, ITU-R BT.1702-3 / WCAG 2.3.1 flash ceilings, and full "
            "reduced-motion static mode."
        ),
    },
    {
        "id": "trust_gate_latency_quality",
        "title": "ControlTrustGate Latency & Quality Floor",
        "site_id": "scalp-eeg",
        "limit": "<40 ms Tier-1 wired route · quality >= 0.55 · sigma_phi < pi/6 rad",
        "mechanism": (
            "SensorProjector refuses Bluetooth A2DP wireless routes and noisy or "
            "lead-off channels into safe-zero whenever latency or phase uncertainty "
            "exceeds Tier-1 bounds."
        ),
    },
    {
        "id": "gdpr_art9_biometric",
        "title": "GDPR Article 9 Biometric & Privacy Boundary",
        "site_id": "chest-ecg",
        "limit": "connect-src 'none' public site · explicit revocable in-app consent",
        "mechanism": (
            "The public atlas sends zero telemetry. In-app physiological capture "
            "requires explicit consent and never performs cycle tracking or medical "
            "diagnosis."
        ),
    },
    {
        "id": "eu_mdr_annex_xvi_exclusion",
        "title": "Non-Invasive Boundary (EU MDR Annex XVI Exclusion)",
        "site_id": "scalp-eeg",
        "limit": "Sensory perception only · zero tDCS / tACS / tRNS / TMS / taVNS",
        "mechanism": (
            "Fluctara acts solely through sound, screen light, and gentle skin "
            "vibration. Transcranial electrical, magnetic, or vagus-nerve stimulation "
            "(tDCS, tACS, tRNS, TMS, taVNS — EU MDR 2017/745 Annex XVI Class III) is "
            "strictly excluded."
        ),
    },
)


def build_loop_simulator_payload(
    loops: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    """Build parameter bounds and deterministic trust-gate rules for the loop simulator."""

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
    return {
        "disclaimer": _SIMULATOR_DISCLAIMER,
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
        "loops": per_loop,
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
            "status_label": "Planned · not integrated yet (Mendi fNIRS; Muse S Athena untested)",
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
                "gate_outcome": "ADMIT · low skin-electrode impedance",
                "summary": (
                    "Uniform low contact impedance keeps 50/60 Hz mains pickup low and "
                    "preserves Tier-1 phase accuracy."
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
                "gate_outcome": "REFUSED · safe-zero latched (lead-off / rail)",
                "summary": (
                    "Lost skin contact drives impedance past 20 kΩ and drops projector "
                    "quality below 0.55; ControlTrustGate latches safe-zero immediately."
                ),
            },
        ],
        "impedance_citation": (
            "Kappenman & Luck (2010), The effects of electrode impedance on data quality "
            "and statistical significance in ERP recordings, Psychophysiology "
            "47(5):888–904, DOI 10.1111/j.1469-8986.2010.01009.x."
        ),
    }


def _is_safe_record_url(url: str) -> bool:
    """Return whether a qualification record URL is root-relative or HTTPS."""

    return url.startswith("https://") or (url.startswith("/") and not url.startswith("//"))


def build_qualification_dossiers(
    catalog: Mapping[DeviceType, DeviceInfo],
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> dict[str, dict[str, object]]:
    """Build per-device bench qualification dossiers synced with ``QUALIFICATION_RECORDS``."""

    dossiers: dict[str, dict[str, object]] = {}
    for dt, info in catalog.items():
        qual = resolve_qualification(info, records)
        rec = records.get(dt)
        gates = dict(_BENCH_GATES_BY_CATEGORY[info.category.value])
        is_verified = (
            info.integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
            and rec is not None
            and rec.qualified
            and rec.record_url is not None
            and rec.evidence_sha256 is not None
            and bool(SHA256_RE.match(rec.evidence_sha256))
            and _is_safe_record_url(rec.record_url)
        )
        measured: dict[str, object] | None = None
        if is_verified and rec is not None:
            measured = {
                "latency_p50_ms": rec.latency_p50_ms,
                "latency_p99_ms": rec.latency_p99_ms,
                "jitter_ms": rec.jitter_ms,
                "packet_loss_pct": rec.packet_loss_pct,
                "tested_environment": rec.tested_environment,
                "firmware_version": rec.firmware_version,
                "evidence_sha256": rec.evidence_sha256,
                "record_url": rec.record_url,
            }
            bench_state = "verified"
            bench_label = "Hardware qualified (Rung 4/4 — verified bench record)"
            v3_stage = "Verification & analytical bench pass (clinical validation: not claimed)"
        elif info.integration is IntegrationStatus.SIMULATED:
            bench_state = "synthetic_reference"
            bench_label = "Synthetic loopback fixture (never promoted to physical hardware)"
            v3_stage = "Software verification fixture only"
        elif info.integration is not IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED:
            bench_state = "adapter_not_built"
            bench_label = "Adapter not built yet (Rung 0/4 — planned)"
            v3_stage = "Not evaluated (adapter precedes bench harness)"
        else:
            rung_num = int(qual["rung"]) if isinstance(qual["rung"], int) else 1
            bench_state = "awaiting_physical_unit"
            bench_label = (
                f"Pending physical bench unit (Rung {rung_num}/4 — "
                f"{str(qual['label']).split(' · ', 1)[-1]})"
            )
            v3_stage = "V3 Verification pending physical hardware replay"

        dossiers[dt.value] = {
            "device_type": dt.value,
            "display_name": info.display_name,
            "schema": MEASURE_QUALIFICATION_SCHEMA_V1,
            "rung": qual["rung"],
            "rung_label": qual["label"],
            "verified": is_verified,
            "bench_state": bench_state,
            "bench_status_label": bench_label,
            "v3_stage": v3_stage,
            "acceptance_gates": gates,
            "measured": measured,
            "v3_citation": (
                "Goldsack et al. (2020), Verification, analytical validation, and clinical "
                "validation (V3), npj Digital Medicine 3:55, DOI 10.1038/s41746-020-0260-4."
            ),
        }
    return dossiers


def _bids_file_for_category(category: DeviceCategory) -> str:
    """Return the canonical BIDS v1.9.0 output filename template for one device category."""

    if category is DeviceCategory.EEG:
        return "sub-01_ses-01_task-fluctara_eeg.edf (+ _channels.tsv)"
    if category is DeviceCategory.FNIRS:
        return "sub-01_ses-01_task-fluctara_nirs.snirf"
    if category is DeviceCategory.HR:
        return "sub-01_ses-01_task-fluctara_recording-cardiac_physio.tsv.gz"
    if category is DeviceCategory.BIOFEEDBACK:
        return "sub-01_ses-01_task-fluctara_recording-eda-ppg_physio.tsv.gz"
    if category is DeviceCategory.HAPTIC:
        return "sub-01_ses-01_task-fluctara_events.tsv"
    return "sub-01_ses-01_task-fluctara_recording-context_physio.tsv.gz"


def build_rig_builder_payload(
    catalog: Mapping[DeviceType, DeviceInfo],
    interfaces: Sequence[Mapping[str, object]],
    loops: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    """Build selectable components, starter presets, and BIDS metadata for the rig builder."""

    sites_by_device: dict[str, list[tuple[str, str]]] = {}
    for iface in interfaces:
        site_id = str(iface["id"])
        site_name = str(iface["site"])
        devices = iface.get("devices")
        if not isinstance(devices, Sequence) or isinstance(devices, str):
            continue
        for dev in devices:
            if not isinstance(dev, Mapping):
                continue
            dt_val = dev.get("device_type")
            if isinstance(dt_val, str) and dt_val:
                pairs = sites_by_device.setdefault(dt_val, [])
                if (site_id, site_name) not in pairs:
                    pairs.append((site_id, site_name))

    items: list[dict[str, object]] = []
    for dt in _RIG_CATALOG_DEVICES:
        info = catalog[dt]
        pairs = sites_by_device.get(dt.value, [])
        pub_status = (
            "works_today"
            if info.integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
            else "planned"
        )
        t_labels = list(
            dict.fromkeys(
                TRANSPORT_LABELS.get(path.transport.value, path.transport.value)
                for path in info.paths
            )
        )
        plats = list(
            dict.fromkeys(
                plat
                for path in info.paths
                for plat in TRANSPORT_PLATFORMS.get(path.transport.value, ())
            )
        )
        items.append(
            {
                "id": dt.value,
                "label": info.display_name,
                "source": "catalog",
                "role": info.category.value,
                "site_ids": [p[0] for p in pairs],
                "site_labels": [p[1] for p in pairs],
                "public_status": pub_status,
                "transports": t_labels,
                "platforms": plats,
                "bids_file": _bids_file_for_category(info.category),
                "a2dp_wireless": False,
            }
        )

    for rt in _RUNTIME_RIG_COMPONENTS:
        items.append(rt.to_dict())

    loop_rules = [
        {
            "id": str(lp["id"]),
            "name": str(lp["name"]),
            "source_site": str(lp["from"]),
            "target_site": str(lp["to"]),
            "secondary_source_site": lp.get("secondary_from"),
            "secondary_target_site": lp.get("secondary_to"),
            "requires_wired_audio": str(lp.get("routing_tier")) == "tier1_sub_cycle_phase_lock",
            "requires_somatic_screen": str(lp["to"]) == "body-tactile",
        }
        for lp in loops
    ]

    return {
        "max_selection": 6,
        "items": items,
        "presets": [dict(preset) for preset in _RIG_PRESETS],
        "loop_rules": loop_rules,
        "bids_standard": "BIDS v1.9.0 + LSL (Lab Streaming Layer)",
    }


def build_haptics_and_safety_payload() -> dict[str, object]:
    """Build cited somatic mechanoreceptor bands and fail-closed safety supervisor boundaries."""

    return {
        "visual_max_brightness": MAXIMUM_VISUAL_BRIGHTNESS,
        "mechanoreceptors": [dict(item) for item in _MECHANORECEPTORS],
        "safety_boundaries": [dict(item) for item in _SAFETY_BOUNDARIES],
    }


def build_lab_payload(
    catalog: Mapping[DeviceType, DeviceInfo],
    interfaces: Sequence[Mapping[str, object]],
    loops: Sequence[Mapping[str, object]],
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> dict[str, object]:
    """Assemble and validate the complete interactive laboratory snapshot payload."""

    payload: dict[str, object] = {
        "schema": LAB_SCHEMA_VERSION,
        "loop_simulator": build_loop_simulator_payload(loops),
        "cranial_views": build_cranial_views_payload(),
        "qualification_dossiers": build_qualification_dossiers(catalog, records),
        "rig_builder": build_rig_builder_payload(catalog, interfaces, loops),
        "haptics_and_safety": build_haptics_and_safety_payload(),
    }
    validate_lab_payload(payload, catalog=catalog, records=records)
    return payload


def _validate_dossiers_section(
    dossiers: object,
    catalog: Mapping[DeviceType, DeviceInfo],
    records: Mapping[DeviceType, QualificationRecord],
) -> None:
    """Refuse missing dossiers or unverified hardware qualification claims."""

    if not isinstance(dossiers, Mapping):
        raise ValueError("lab.qualification_dossiers must be a mapping")
    expected = {dt.value for dt in catalog}
    if set(dossiers.keys()) != expected:
        raise ValueError("lab.qualification_dossiers must cover every DEVICE_CATALOG entry")

    for dt, info in catalog.items():
        entry = dossiers[dt.value]
        if not isinstance(entry, Mapping):
            raise ValueError(f"lab.qualification_dossiers[{dt.value!r}] must be a mapping")
        verified = entry.get("verified") is True
        measured = entry.get("measured")
        if verified:
            rec = records.get(dt)
            if (
                info.integration is not IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
                or rec is None
                or not rec.qualified
            ):
                raise ValueError(
                    f"lab dossier {dt.value!r} cannot claim verified hardware qualification "
                    "without a qualified QualificationRecord"
                )
            if not isinstance(measured, Mapping):
                raise ValueError(f"lab dossier {dt.value!r} verified record missing measured data")
            digest = str(measured.get("evidence_sha256", ""))
            url = str(measured.get("record_url", ""))
            if not SHA256_RE.match(digest) or not _is_safe_record_url(url):
                raise ValueError(
                    f"lab dossier {dt.value!r} requires a 64-hex SHA-256 digest and safe record_url"
                )
        elif measured is not None:
            raise ValueError(
                f"lab dossier {dt.value!r} must not fabricate measured bench metrics before rung 4"
            )


def _validate_rig_and_safety_sections(
    lab: Mapping[str, object],
    catalog: Mapping[DeviceType, DeviceInfo],
) -> None:
    """Validate rig builder item/preset integrity and cited somatic/safety rules."""

    rig = lab.get("rig_builder")
    if not isinstance(rig, Mapping):
        raise ValueError("lab.rig_builder must be a mapping")
    items = rig.get("items")
    presets = rig.get("presets")
    if not isinstance(items, Sequence) or isinstance(items, str) or not items:
        raise ValueError("lab.rig_builder.items must be a non-empty sequence")
    item_ids: set[str] = set()
    for item in items:
        if not isinstance(item, Mapping):
            raise ValueError("every lab.rig_builder.items entry must be a mapping")
        iid = str(item.get("id", ""))
        item_ids.add(iid)
        if item.get("source") == "catalog":
            dt = DeviceType(iid)
            info = catalog[dt]
            expected_status = (
                "works_today"
                if info.integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
                else "planned"
            )
            if item.get("public_status") != expected_status:
                raise ValueError(f"lab rig item {iid!r} public_status drifted from catalog")
    if not isinstance(presets, Sequence) or isinstance(presets, str) or len(presets) < 3:
        raise ValueError("lab.rig_builder.presets must define at least 3 presets")
    for preset in presets:
        if not isinstance(preset, Mapping):
            raise ValueError("every lab.rig_builder.presets entry must be a mapping")
        p_items = preset.get("items")
        if not isinstance(p_items, Sequence) or isinstance(p_items, str) or not p_items:
            raise ValueError("every rig preset must list item IDs")
        for ref in p_items:
            if str(ref) not in item_ids:
                raise ValueError(f"rig preset references unknown item {ref!r}")

    safety = lab.get("haptics_and_safety")
    if not isinstance(safety, Mapping):
        raise ValueError("lab.haptics_and_safety must be a mapping")
    if safety.get("visual_max_brightness") != MAXIMUM_VISUAL_BRIGHTNESS:
        raise ValueError("lab.haptics_and_safety.visual_max_brightness drifted from contract")
    receptors = safety.get("mechanoreceptors")
    if not isinstance(receptors, Sequence) or isinstance(receptors, str) or len(receptors) < 4:
        raise ValueError("lab.haptics_and_safety.mechanoreceptors must list at least 4 bands")
    for band in receptors:
        if not isinstance(band, Mapping) or not str(band.get("citation", "")).strip():
            raise ValueError("every mechanoreceptor band requires a primary citation")
    boundaries = safety.get("safety_boundaries")
    if not isinstance(boundaries, Sequence) or isinstance(boundaries, str) or len(boundaries) < 6:
        raise ValueError("lab.haptics_and_safety.safety_boundaries must list at least 6 rules")
    joined = " ".join(str(b.get("mechanism", "")) for b in boundaries if isinstance(b, Mapping))
    for token in ("tDCS", "tACS", "TMS", "taVNS", "EU MDR"):
        if token not in joined:
            raise ValueError(
                f"lab safety boundaries missing non-invasive exclusion token {token!r}"
            )


def validate_lab_payload(
    lab: Mapping[str, object],
    *,
    catalog: Mapping[DeviceType, DeviceInfo],
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> None:
    """Refuse malformed lab schemas, unverified bench claims, or missing citations/boundaries."""

    if lab.get("schema") != LAB_SCHEMA_VERSION:
        raise ValueError(f"lab.schema must equal {LAB_SCHEMA_VERSION!r}")

    sim = lab.get("loop_simulator")
    if not isinstance(sim, Mapping):
        raise ValueError("lab.loop_simulator must be a mapping")
    if "not live physiological" not in str(sim.get("disclaimer", "")).lower():
        raise ValueError("lab.loop_simulator must carry a non-live synthetic disclaimer")
    if sim.get("tier1_max_latency_ms") != TIER1_MAX_LATENCY_MS:
        raise ValueError("lab.loop_simulator.tier1_max_latency_ms must equal 40")
    a2dp_ms = sim.get("a2dp_latency_ms")
    if not isinstance(a2dp_ms, int) or a2dp_ms <= TIER1_MAX_LATENCY_MS:
        raise ValueError("lab.loop_simulator.a2dp_latency_ms must exceed tier1_max_latency_ms")

    cranial = lab.get("cranial_views")
    if not isinstance(cranial, Mapping):
        raise ValueError("lab.cranial_views must be a mapping")
    modes = cranial.get("modes")
    if not isinstance(modes, Sequence) or isinstance(modes, str):
        raise ValueError("lab.cranial_views.modes must be a sequence")
    mode_ids = {str(m.get("id", "")) for m in modes if isinstance(m, Mapping)}
    if mode_ids != {"eeg_10_20", "fnirs_optodes", "in_ear_eeg"}:
        raise ValueError(f"lab.cranial_views.modes drifted: {sorted(mode_ids)}")
    for key in ("fnirs_optodes", "in_ear_eeg"):
        view = cranial.get(key)
        if not isinstance(view, Mapping) or view.get("status") != "planned":
            raise ValueError(f"lab.cranial_views.{key} must honestly carry planned status")
        cites = view.get("citations")
        if not isinstance(cites, Sequence) or isinstance(cites, str) or not cites:
            raise ValueError(f"lab.cranial_views.{key} must carry primary citations")
    imp = cranial.get("impedance_presets")
    if not isinstance(imp, Sequence) or isinstance(imp, str):
        raise ValueError("lab.cranial_views.impedance_presets must be a sequence")
    imp_ids = {str(p.get("id", "")) for p in imp if isinstance(p, Mapping)}
    if imp_ids != {"off", "good", "marginal", "leadoff"}:
        raise ValueError(f"lab.cranial_views.impedance_presets drifted: {sorted(imp_ids)}")

    _validate_dossiers_section(lab.get("qualification_dossiers"), catalog, records)
    _validate_rig_and_safety_sections(lab, catalog)
