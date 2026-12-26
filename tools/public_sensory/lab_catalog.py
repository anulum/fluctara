# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Curated laboratory thresholds, rigs, mechanoreceptors, and safety rules
"""Curated bench gates, runtime rig components, mechanoreceptors, and safety bounds."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.devices.catalog import DeviceCategory, DeviceType
from tools.public_sensory_content import (
    EEGO_MODELS,
    EXPLORE_MODELS,
    KNIGHT_MODELS,
    SYNCHRONI_MODELS,
)

LAB_SCHEMA_VERSION: Final[str] = "fluctara.sensory-lab.v1"
SHA256_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9a-f]{64}$")

QUALITY_ADMIT_THRESHOLD: Final[float] = 0.55
TIER1_MAX_LATENCY_MS: Final[int] = 40
WIRED_LATENCY_MS: Final[int] = 14
A2DP_LATENCY_MS: Final[int] = 180

SIMULATOR_DISCLAIMER: Final[str] = (
    "Synthetic browser model — illustrates SensorProjector and ControlTrustGate "
    "behaviour; not live physiological measurement."
)

#: Prespecified hardware bench acceptance targets by device category.
BENCH_GATES_BY_CATEGORY: Final[Mapping[str, Mapping[str, object]]] = {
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

RIG_CATALOG_DEVICES: Final[tuple[DeviceType, ...]] = (
    DeviceType.POLAR_H10,
    DeviceType.POLAR_VERITY,
    DeviceType.GENERIC_BLE_HR,
    DeviceType.MUSE_2,
    DeviceType.MUSE_S,
    DeviceType.MUSE_2016,
    DeviceType.MUSE_2016_BLED,
    DeviceType.MUSE_S_BLED,
    DeviceType.MUSE_2_BLED,
    DeviceType.CALLIBRI_EEG,
    DeviceType.CALLIBRI_EMG,
    DeviceType.GFORCE_PRO,
    DeviceType.GFORCE_DUAL,
    DeviceType.CALLIBRI_ECG,
    *EXPLORE_MODELS,
    *KNIGHT_MODELS,
    DeviceType.FREEEEG32,
    DeviceType.FREEEEG128,
    DeviceType.IRONBCI_32,
    *EEGO_MODELS,
    *SYNCHRONI_MODELS,
    DeviceType.PIEEG,
    DeviceType.ENOPHONE,
    DeviceType.BRAINBIT,
    DeviceType.BRAINBIT_BLED,
    DeviceType.NEUROSITY_CROWN,
    DeviceType.OPENBCI_GANGLION,
    DeviceType.OPENBCI_GANGLION_NATIVE,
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


RUNTIME_RIG_COMPONENTS: Final[tuple[RuntimeRigComponent, ...]] = (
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
        label=f"Screen Visual Pacer (<= {MAXIMUM_VISUAL_BRIGHTNESS * 100:g}% brightness)",
        role="visual_output",
        site_id="eyes-visual",
        site_label="Eyes (Visual Pacer)",
        public_status="works_today",
        transports=("Canvas / WebGL (ITU-R BT.1702-3)",),
        platforms=("Any modern browser",),
        bids_file="sub-01_ses-01_task-fluctara_events.tsv",
    ),
)

RIG_PRESETS: Final[tuple[Mapping[str, object], ...]] = (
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
        "summary": "16-channel EEG, Polar H10 ECG, wired audio, and tactile stem.",
        "items": [
            "openbci_cyton_daisy",
            "polar_h10",
            "ears_wired_dac",
            "tactile_4ch",
        ],
    },
)

MECHANORECEPTORS: Final[tuple[Mapping[str, object], ...]] = (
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

SAFETY_BOUNDARIES: Final[tuple[Mapping[str, object], ...]] = (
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
        "limit": (
            f"Max brightness {MAXIMUM_VISUAL_BRIGHTNESS * 100:g}% "
            f"({MAXIMUM_VISUAL_BRIGHTNESS:g}) · <3 Hz flash cap"
        ),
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
