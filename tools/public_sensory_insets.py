# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Regional anatomical zoom plates and 32-site expansion generator for /sensory/
"""Generate three high-magnification regional anatomical zoom plates and 13 new sites.

Together with the 19 primary whole-body anchor interfaces in
``tools/public_sensory_content.py``, this module brings the interactive
``/sensory/`` atlas to 32 mapped anatomical and ambient interfaces across three
collision-free clinical zoom plates (Head/Ear/Vagus, Thorax/Epigastrium, and
Palmar Hand/Plantar Foot/Contactless Room) without inflating the static HTML
byte budget or adding status claims beyond ``not_integrated``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from fluctara.devices.catalog import IntegrationStatus
from tools.public_sensory_content import (
    INTERFACE_SPECS,
    Direction,
    InterfaceSpec,
    RuntimeDeviceEntry,
)

InsetPlateId = Literal["cranial-auricular", "thorax-epigastrium", "distal-ambient"]

INSETS_SCHEMA_VERSION: Final[str] = "fluctara.sensory-insets.v1"
WHOLE_BODY_SITE_COUNT: Final[int] = 19
REGIONAL_SITE_COUNT: Final[int] = 13
TOTAL_MAPPED_SITE_COUNT: Final[int] = WHOLE_BODY_SITE_COUNT + REGIONAL_SITE_COUNT
MIN_LABEL_VERTICAL_GAP: Final[float] = 22.0
INSETS_DISCLAIMER: Final[str] = (
    "Regional zoom plates and extended anatomical or room modalities are shown for "
    "sensor-placement orientation and architectural transparency. Planned modalities "
    "are not integrated yet; Fluctara is not a medical device."
)

PLATE_ORDER: Final[tuple[InsetPlateId, ...]] = (
    "cranial-auricular",
    "thorax-epigastrium",
    "distal-ambient",
)


@dataclass(frozen=True)
class RegionalSiteSpec:
    """One specialized regional or contactless ambient sensing/actuation interface."""

    id: str
    plate_id: InsetPlateId
    site: str
    modality: str
    direction: Direction
    short_label: str
    wave_kind: str
    summary: str
    landmark_detail: str
    note: str
    citation: str
    planned_routes: tuple[RuntimeDeviceEntry, ...]

    def to_inspector_dict(self) -> dict[str, object]:
        """Serialise into the same shape consumed by ``#inspector`` and ``#wave-canvas``."""

        devices = [entry.to_dict() for entry in self.planned_routes]
        count = len(devices)
        return {
            "id": self.id,
            "plate_id": self.plate_id,
            "scope": "regional",
            "site": self.site,
            "modality": self.modality,
            "direction": self.direction,
            "status": "planned",
            "catalog_status": IntegrationStatus.NOT_INTEGRATED.value,
            "status_counts": {"works_today": 0, "simulated": 0, "planned": count},
            "status_breakdown": f"○ {count} planned",
            "callout_status": "○ Planned",
            "has_simulated": False,
            "views": ["zoom"],
            "short_label": self.short_label,
            "wave_kind": self.wave_kind,
            "summary": self.summary,
            "landmark_detail": self.landmark_detail,
            "devices": devices,
            "note": self.note,
            "citation": self.citation,
        }


@dataclass(frozen=True)
class InsetPinSpec:
    """One collision-free interactive callout pin inside a 460x320 zoom plate."""

    site_id: str
    label: str
    x: float
    y: float
    lx: float
    ly: float
    align: Literal["start", "end"]
    is_regional: bool

    def to_dict(self) -> dict[str, object]:
        """Serialise one zoom-plate pin."""

        return {
            "site_id": self.site_id,
            "label": self.label,
            "x": self.x,
            "y": self.y,
            "lx": self.lx,
            "ly": self.ly,
            "align": self.align,
            "is_regional": self.is_regional,
        }


@dataclass(frozen=True)
class InsetReticleSpec:
    """Subtle dashed magnifier reticle on the anterior whole-body SVG."""

    plate_id: InsetPlateId
    cx: float
    cy: float
    rx: float
    ry: float

    def to_dict(self) -> dict[str, object]:
        """Serialise one whole-body magnifier reticle."""

        return {
            "plate_id": self.plate_id,
            "cx": self.cx,
            "cy": self.cy,
            "rx": self.rx,
            "ry": self.ry,
        }


@dataclass(frozen=True)
class InsetPlateSpec:
    """High-magnification interactive regional anatomical SVG plate (460x320 viewBox)."""

    id: InsetPlateId
    title: str
    short_title: str
    orientation: str
    summary: str
    citation: str
    outline_path: str
    internal_path: str
    vessel_nerve_path: str
    accent_path: str
    pins: tuple[InsetPinSpec, ...]

    def to_dict(self) -> dict[str, object]:
        """Serialise one regional zoom plate."""

        return {
            "id": self.id,
            "title": self.title,
            "short_title": self.short_title,
            "orientation": self.orientation,
            "summary": self.summary,
            "citation": self.citation,
            "viewBox": "0 0 460 320",
            "outline_path": self.outline_path,
            "internal_path": self.internal_path,
            "vessel_nerve_path": self.vessel_nerve_path,
            "accent_path": self.accent_path,
            "pins": [pin.to_dict() for pin in self.pins],
        }


def _planned(name: str, detail: str) -> RuntimeDeviceEntry:
    return RuntimeDeviceEntry(
        name=name,
        public_status="planned",
        integration=IntegrationStatus.NOT_INTEGRATED.value,
        detail=detail,
    )


REGIONAL_SITE_SPECS: Final[tuple[RegionalSiteSpec, ...]] = (
    # ── Plate I: Cranial, Auricular, Jaw & Cervical Vagus (5 new regional sites) ──
    RegionalSiteSpec(
        id="ear-eeg",
        plate_id="cranial-auricular",
        site="Ear Canal, Concha & Mastoid (cEEGrid)",
        modality="In-Ear & Circum-Auricular EEG",
        direction="measures",
        short_label="In-Ear / cEEGrid",
        wave_kind="eeg",
        summary=(
            "Discrete in-ear canal, cymba conchae, and circum-auricular mastoid EEG "
            "electrodes capturing sleep spindles, auditory steady-state responses, and "
            "alpha modulation without a full scalp cap."
        ),
        landmark_detail=(
            "External auditory canal (EL1/EL2), cymba conchae (ABVN overlap), and "
            "C-shaped circum-auricular mastoid flex array (cEEGrid)."
        ),
        note=(
            "Planned integration (passive sensing only). Lower dipole amplitude than full "
            "10–20 caps requires dedicated ear-canal reference calibration."
        ),
        citation=(
            "Looney et al. (2012), IEEE Signal Process. Mag. 29(6):101–112; "
            "Debener et al. (2015), Sci. Rep. 5:16743, DOI 10.1038/srep16743."
        ),
        planned_routes=(
            _planned(
                "Brain Products cEEGrid (via LSL)",
                "10-channel circum-auricular flex-printed electrode array around the mastoid.",
            ),
            _planned(
                "Enophone / NextSense / IDUN Guardian",
                "Partner-gated or BrainFlow in-ear EEG acoustic sleep and focus form factors.",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="eyes-pupillometry",
        plate_id="cranial-auricular",
        site="Pupil & Periocular Canthi",
        modality="200 Hz Infrared Pupillometry & EOG",
        direction="measures",
        short_label="IR Pupillometry",
        wave_kind="pupil",
        summary=(
            "High-rate infrared pupil-diameter tracking (mm) paired with periocular EOG "
            "blink and saccade telemetry indexing locus coeruleus–noradrenergic (LC-NE) "
            "arousal and cognitive load."
        ),
        landmark_detail=(
            "Pupil sphincter/dilator margin (monocular or binocular IR illumination) plus "
            "lateral/vertical canthal EOG fiducials for blink-occlusion rejection."
        ),
        note=(
            "Planned LSL and open-TCP ingestion feeding BIDS eye-tracking (BEP020). Zero "
            "eye-video frames are persisted."
        ),
        citation=(
            "Joshi et al. (2016), Relationships between pupil diameter and neuronal activity "
            "in the locus coeruleus, Neuron 89(1):221–234, DOI 10.1016/j.neuron.2015.11.028."
        ),
        planned_routes=(
            _planned(
                "Pupil Labs Neon / Core (LSL)",
                "200 Hz binocular infrared pupillometry and gaze over local Lab Streaming Layer.",
            ),
            _planned(
                "Tobii Pro / Gazepoint / SR Research EyeLink",
                "Research eye-tracker streams via LSL or Open Gaze TCP with blink interpolation.",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="jaw-semg",
        plate_id="cranial-auricular",
        site="Masseter, Temporalis & Upper Trapezius",
        modality="Craniofacial & Trapezius sEMG (Artefact Veto)",
        direction="measures",
        short_label="Jaw / Trap sEMG",
        wave_kind="semg",
        summary=(
            "High-bandwidth (500–2000 Hz) surface electromyography over jaw-closing and "
            "neck-tension muscles tracking somatic bracing and driving real-time 20–200 Hz "
            "myogenic artefact vetoes for scalp EEG loops."
        ),
        landmark_detail=(
            "Mandibular angle (m. masseter), temporal fossa (m. temporalis), and midpoint "
            "between C7 and acromion (upper m. trapezius, SENIAM guideline)."
        ),
        note=(
            "Planned LSL/BrainFlow/WebSerial myography lane. Jaw-clench bursts veto Tier-1 "
            "EEG phase triggers before false stimulation can fire."
        ),
        citation=(
            "Hermens et al. (2000), SENIAM recommendations, J. Electromyogr. Kinesiol. "
            "10(5):361–374; Muthukumaraswamy (2013), Front. Hum. Neurosci. 7:138."
        ),
        planned_routes=(
            _planned(
                "Delsys Trigno / Cometa / Noraxon (LSL)",
                "Wireless research surface EMG nodes streaming raw 1–2 kHz waveforms via LSL.",
            ),
            _planned(
                "PLUX biosignalsplux / MyoWare 2.0",
                "Open-hardware bipolar sEMG sensors via LSL or local WebSerial bridge.",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="nose-capnography",
        plate_id="cranial-auricular",
        site="Nasal Vestibule",
        modality="Nasal Capnography (EtCO2 Hypocapnia Guard)",
        direction="measures",
        short_label="Nasal EtCO2",
        wave_kind="capno",
        summary=(
            "Sidestream end-tidal CO2 (EtCO2, mmHg) waveform monitoring preventing "
            "unintended hyperventilation during paced breathing sessions through an "
            "automatic hypocapnia (< 30 mmHg) pacing slowdown guard."
        ),
        landmark_detail=(
            "Bilateral nasal prong sampling cannula seated at the anterior nares capturing "
            "alveolar plateau CO2 on every exhalation."
        ),
        note=(
            "Planned safety-monitoring lane for breath-pacing research. Fluctara is not a "
            "clinical capnograph or medical alarm."
        ),
        citation=(
            "Meuret et al. (2008), Feedback of end-tidal pCO2 as a therapeutic approach for "
            "panic disorder, J. Psychiatr. Res. 42(7):560–568."
        ),
        planned_routes=(
            _planned(
                "Nonin RespSense / Masimo / Medtronic Microstream",
                "Local serial or LSL research capnography bridge with < 30 mmHg pacing guard.",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="ears-bone-conduction",
        plate_id="cranial-auricular",
        site="Zygomatic Arch & Mastoid Bone",
        modality="Bone-Conduction Audio Routing",
        direction="acts",
        short_label="Bone Conduction",
        wave_kind="binaural",
        summary=(
            "Open-ear transcranial bone-conduction acoustic actuation keeping the ear canal "
            "unobstructed for ambient awareness or simultaneous in-ear EEG sensing."
        ),
        landmark_detail=(
            "Pre-auricular zygomatic pad anterior to the tragus coupling vibrations into "
            "the temporal bone and bilateral cochleae."
        ),
        note=(
            "Planned calibration profile. Interaural skull cross-talk attenuates pure "
            "binaural separation, so amplitude-modulated or monaural cues are preferred."
        ),
        citation=(
            "Stenfelt & Goode (2005), Bone-conducted sound: physiological and clinical "
            "aspects, Otol. Neurotol. 26(6):1245–1261."
        ),
        planned_routes=(
            _planned(
                "Shokz OpenRun Pro 2 / OpenComm (OS Audio Sink)",
                "Zero-SDK multichannel audio routing with monaural/AM cross-talk compensation.",
            ),
        ),
    ),
    # ── Plate II: Thorax, Precordium, Diaphragm & Epigastrium (3 new regional sites) ──
    RegionalSiteSpec(
        id="chest-scg",
        plate_id="thorax-epigastrium",
        site="Lower Sternum / Xiphoid & Dual-Band Thorax",
        modality="Sternal Seismocardiography (SCG) & Dual-Band RIP",
        direction="measures",
        short_label="Sternal SCG",
        wave_kind="scg",
        summary=(
            "Dorsoventral sternal micro-accelerometry resolving aortic valve opening (AO) "
            "and pre-ejection period (PEP), paired with Konno-Mead dual-band thoracic and "
            "abdominal Respiratory Inductance Plethysmography (RIP)."
        ),
        landmark_detail=(
            "Lower sternal body above xiphoid (z-axis MEMS) plus paired upper-thoracic and "
            "umbilical inductance bands quantifying ribcage-to-abdomen phase angle."
        ),
        note=(
            "Planned cardiorespiratory research lane extending single-belt breath pacing "
            "with sympathetic contractility (PEP) and thoracoabdominal synchrony."
        ),
        citation=(
            "Inan et al. (2015), Ballistocardiography and seismocardiography: a review, "
            "IEEE J. Biomed. Health Inform. 19(4):1414–1427; Konno & Mead (1967)."
        ),
        planned_routes=(
            _planned(
                "Cardiosense / Polar H10 200 Hz MEMS (SCG)",
                "Sternal z-axis micro-vibration extraction paired with simultaneous ECG R-peaks.",
            ),
            _planned(
                "Hexoskin / biosignalsplux RIP / Vernier Go Direct",
                "Dual-band Konno-Mead thoracic and abdominal inductance belt profiles.",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="epigastrium-egg",
        plate_id="thorax-epigastrium",
        site="Mid-Epigastrium (Gastric Antrum)",
        modality="Epigastric Electrogastrography (0.05 Hz EGG)",
        direction="measures",
        short_label="Epigastric EGG",
        wave_kind="egg",
        summary=(
            "Non-invasive cutaneous recording of the 0.05 Hz (3 cycles/min) gastric slow "
            "wave measuring gut–brain vagal interoceptive coupling with cortical alpha."
        ),
        landmark_detail=(
            "Midpoint between xiphoid process and umbilicus with lateral reference along "
            "the left subcostal margin overlying the gastric pacemaker antrum."
        ),
        note=(
            "Planned research biosignal pipeline requiring ultra-low-frequency DC-coupled "
            "filtering (0.02–0.15 Hz) and motion-artefact rejection."
        ),
        citation=(
            "Wolpert, Rebollo & Tallon-Baudry (2020), Electrogastrography for "
            "psychophysiological research, Psychophysiology 57(9):e13599."
        ),
        planned_routes=(
            _planned(
                "OpenBCI Cyton / biosignalsplux Ag/AgCl EGG Montage",
                "Multi-electrode cutaneous epigastric montage via BrainFlow or LSL.",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="core-temp",
        plate_id="thorax-epigastrium",
        site="Lateral Ribcage / Axilla",
        modality="Heat-Flux Core Body Temperature & Sweat Patch",
        direction="measures",
        short_label="Heat-Flux CORE",
        wave_kind="slow",
        summary=(
            "Dual-sensor heat-flux estimation of core body temperature circadian nadir "
            "paired with microfluidic sweat-rate and electrolyte research patches."
        ),
        landmark_detail=(
            "Lateral thoracic wall along the anterior axillary line on a heart-rate strap "
            "or dermal patch where subcutaneous heat flux tracks core temperature."
        ),
        note=(
            "Planned open BLE GATT thermal integration and research microfluidic contract. "
            "Informational trend only — not a medical thermometer."
        ),
        citation=(
            "Niedermann et al. (2014), Prediction of human core body temperature using "
            "non-invasive measurement methods, Int. J. Biometeorol. 58(1):7–15."
        ),
        planned_routes=(
            _planned(
                "greenTEG CORE / Cosinuss c-med° alpha (BLE GATT)",
                "Open Bluetooth Core Body Temperature GATT service and in-ear thermal stream.",
            ),
            _planned(
                "Epicore Biosystems / Nix Biosensors",
                "Planned microfluidic dermal sweat-rate and electrolyte research telemetry.",
            ),
        ),
    ),
    # ── Plate III: Palmar Hand, Distal Wrist, Plantar Foot & Contactless Room (5 new sites) ──
    RegionalSiteSpec(
        id="hand-palmar-eda",
        plate_id="distal-ambient",
        site="Thenar / Hypothenar Palm & Volar Phalanges",
        modality="Palmar Phasic EDA & Digital SpO2 Oximetry",
        direction="measures",
        short_label="Palmar EDA / SpO2",
        wave_kind="eda",
        summary=(
            "Gold-standard palmar eccrine electrodermal activity (0.05–2 Hz phasic SCR "
            "and tonic SCL) alongside distal phalanx transmissive SpO2 and ring PPG."
        ),
        landmark_detail=(
            "Glabrous thenar/hypothenar eminences and middle volar phalanges (highest "
            "eccrine sweat-gland density, 200–600 glands/cm²) plus digital pulp oximetry."
        ),
        note=(
            "Planned high-sensitivity sympathetic arousal lane complementing wrist EDA "
            "where palmar eccrine responsiveness is markedly stronger."
        ),
        citation=(
            "Boucsein et al. (2012), Publication recommendations for electrodermal "
            "measurements, Psychophysiology 49(8):1017–1034."
        ),
        planned_routes=(
            _planned(
                "BIOPAC / PLUX / Shimmer Palmar Ag/AgCl EDA (LSL)",
                "Isotonic 0.5% NaCl palmar electrodermal electrodes via local LSL stream.",
            ),
            _planned(
                "Ultrahuman Ring AIR / RingConn / Masimo / Nonin",
                "Distal digital PPG and finger pulse-oximetry routes (planned).",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="wrist-thermal",
        plate_id="distal-ambient",
        site="Distal Volar Wrist (Thermoreceptor Field)",
        modality="Volar Wrist Peltier Thermal Wave",
        direction="acts",
        short_label="Peltier Thermal",
        wave_kind="slow",
        summary=(
            "Slow, bounded warm and cool Peltier thermal waveforms delivered to dense "
            "volar wrist thermoreceptors for gentle interoceptive down-regulation."
        ),
        landmark_detail=(
            "Volar distal wrist surface immediately proximal to the carpal crease where "
            "cutaneous thermal sensitivity drives rapid whole-body comfort perception."
        ),
        note=(
            "Planned actuator profile strictly bounded to [15, 42] °C and <= 1.0 °C/s "
            "rate of change behind a neuropathy and circulatory safety screen."
        ),
        citation=(
            "Choi et al. (2020), Thermal sensation and autonomic comfort modulation via "
            "localized wrist warming and cooling, Sci. Rep. 10:15725."
        ),
        planned_routes=(
            _planned(
                "Embr Wave 2 (Local Bridge BLE)",
                "Planned rate-clamped [15, 42] °C Peltier thermal pulse actuator profile.",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="feet-baropodometry",
        plate_id="distal-ambient",
        site="Plantar Heel, Metatarsal Arch & Hallux",
        modality="Plantar Baropodometry & Postural CoP Sway",
        direction="measures",
        short_label="Plantar CoP",
        wave_kind="cop",
        summary=(
            "In-shoe plantar pressure distribution matrices computing real-time Center-of-"
            "Pressure (CoP) sway velocity, 95% sway ellipse area, and standing balance."
        ),
        landmark_detail=(
            "Calcaneal heel pad, lateral longitudinal arch, 1st–5th metatarsal heads, and "
            "hallux pressure zones under quiet standing or somatic grounding."
        ),
        note=(
            "Planned somatic posture and proprioceptive grounding lane via BLE/LSL "
            "research insoles."
        ),
        citation=(
            "Winter (1995), Human balance and posture control during standing and walking, "
            "Gait Posture 3(4):193–214, DOI 10.1016/0966-6362(96)82849-9."
        ),
        planned_routes=(
            _planned(
                "Moticon OpenGO / XSENSOR Pressure Insoles (LSL/BLE)",
                "Wireless plantar force-plate matrices streaming CoP trajectory and gait events.",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="room-sleep-field",
        plate_id="distal-ambient",
        site="Bed Mattress & Bedside 0.5–2.0 m Envelope",
        modality="Contactless Under-Mattress BCG & 60 GHz Radar",
        direction="measures",
        short_label="BCG & 60GHz Radar",
        wave_kind="bcg",
        summary=(
            "Zero-wearable overnight cardiac ballistocardiography (BCG) and contactless "
            "60 GHz FMCW millimetre-wave respiratory radar for unconstrained sleep tracking."
        ),
        landmark_detail=(
            "Ferroelectret mattress strip positioned beneath the thorax plus bedside "
            "60 GHz directional radar lobe spanning 0.5–2.0 m across the bed surface."
        ),
        note=(
            "Planned contactless lane strictly gated by encrypted local storage "
            "(_seal_at_rest) and multi-occupant consent refusal when two sleepers overlap."
        ),
        citation=(
            "Pino et al. (2017), Non-invasive BCG monitoring of cardiac and respiratory "
            "activity during sleep, IEEE EMBC 2017:3830–3833."
        ),
        planned_routes=(
            _planned(
                "Emfit QS (Local LAN WS/HTTP)",
                "Under-mattress ferroelectret BCG strip streaming heart and breath waveforms.",
            ),
            _planned(
                "Somnofy / Sleepiz (60 GHz mmWave Radar)",
                "Contactless bedside radar gated by explicit multi-occupant consent policy.",
            ),
        ),
    ),
    RegionalSiteSpec(
        id="room-ambient-actuation",
        plate_id="distal-ambient",
        site="Room Luminaire & Bedside Olfactory Space",
        modality="Circadian Room Lighting (< 3 Hz) & Olfactory TMR",
        direction="acts",
        short_label="Light & Olfactory",
        wave_kind="step",
        summary=(
            "Open-protocol ambient room lighting smoothly synchronized to slow breath "
            "cadence (< 3 Hz photosafety ceiling) plus SWS-gated olfactory memory cues."
        ),
        landmark_detail=(
            "Diffuse wall-wash RGBWW ambient lighting (strictly below 3 Hz / ITU-R "
            "BT.1702-3) and directional bedside scent diffuser locked to deep SWS windows."
        ),
        note=(
            "Planned room-bridge actuation. Commands >= 3 Hz flicker or olfactory pulses "
            "during micro-arousals fail closed before emission."
        ),
        citation=(
            "Rasch et al. (2007), Odor cues during slow-wave sleep prompt declarative "
            "memory consolidation, Science 315(5817):1426–1429."
        ),
        planned_routes=(
            _planned(
                "WLED (UDP/DDP) / OpenRGB / Art-Net 4 / Signify Hue",
                "Local ambient lighting bridge strictly clamped below 3 Hz photosafety limit.",
            ),
            _planned(
                "OVR Technology Scent Diffuser (SWS-TMR Bridge)",
                "Planned olfactory cue actuator gated by sleep-stage arousal suppression.",
            ),
        ),
    ),
)

_REGIONAL_BY_ID: Final[Mapping[str, RegionalSiteSpec]] = {
    spec.id: spec for spec in REGIONAL_SITE_SPECS
}

#: Subtle dashed anatomical magnifier reticles mounted inside #internal-front on #body-svg.
WHOLE_BODY_RETICLES: Final[tuple[InsetReticleSpec, ...]] = (
    InsetReticleSpec(plate_id="cranial-auricular", cx=230.0, cy=92.0, rx=46.0, ry=52.0),
    InsetReticleSpec(plate_id="thorax-epigastrium", cx=230.0, cy=258.0, rx=70.0, ry=84.0),
    InsetReticleSpec(plate_id="distal-ambient", cx=230.0, cy=560.0, rx=138.0, ry=142.0),
)

INSET_PLATES: Final[tuple[InsetPlateSpec, ...]] = (
    InsetPlateSpec(
        id="cranial-auricular",
        title="Plate I · Head, Ear, Jaw & Cervical Vagus (14 Sites)",
        short_title="Head, Ear & Vagus (14)",
        orientation="3/4 Lateral Craniofacial & Auricular Reference",
        summary=(
            "High-magnification lateral head and ear plate separating 10–20 scalp EEG, "
            "prefrontal fNIRS, 200 Hz IR pupillometry, nasal EtCO2, in-ear/cEEGrid EEG, "
            "bone conduction, masseter/trapezius sEMG, and cervical vagus (CN X)."
        ),
        citation=(
            "Jasper (1958); Looney et al. (2012); Debener et al. (2015); "
            "Joshi et al. (2016); Berthoud & Neuhuber (2000)."
        ),
        # 3/4 lateral cranium facing left (x=152..302, y=28..298) + detailed pinna & neck.
        outline_path=(
            "M228 28C268 28 298 62 298 112C298 144 288 170 274 192"
            "L276 244Q292 268 308 292L196 292Q202 264 200 236"
            "Q184 236 174 226Q166 218 168 206L164 198L168 190"
            "L162 174L152 162Q158 148 164 134Q160 124 166 112"
            "Q164 82 182 54C196 36 212 28 228 28Z"
        ),
        # Cranial vault inner table, orbital globe + pupil, ear pinna + concha + canal + cEEGrid,
        # jaw masseter/temporalis outline.
        internal_path=(
            "M184 74C198 46 254 44 278 76C288 94 284 128 268 142"
            "M172 128Q186 118 202 128Q186 138 172 128Z"
            "M181 128a5 5 0 1 0 10 0a5 5 0 1 0-10 0"
            "M252 146C262 136 278 144 276 164C274 180 262 188 254 180"
            "C250 172 254 164 260 160C256 154 252 152 252 146Z"
            "M258 160a4 6 0 1 0 8 0a4 6 0 1 0-8 0"
            "M248 138C268 128 286 144 284 170C282 188 266 196 252 190"
            "M218 176L242 178L238 224L214 218Z"
        ),
        # Cervical vagus nerve (CN X) + auricular vagus (ABVN) + upper trapezius contour.
        vessel_nerve_path=(
            "M236 148Q248 154 260 158"
            "M236 148C236 184 232 232 230 292"
            "M244 156C246 196 244 240 242 292"
            "M274 200Q284 242 298 288"
        ),
        # Prefrontal optode arc + zygomatic bone-conduction pad + nasal airflow hint.
        accent_path=(
            "M170 84Q188 74 206 82M242 182a7 4 0 1 0 14 0a7 4 0 1 0-14 0M152 166Q162 168 170 166"
        ),
        pins=(
            # Left column (7 pins, 42 px spacing: 32..284)
            InsetPinSpec("scalp-eeg", "10–20 Scalp EEG", 218, 42, 128, 32, "end", False),
            InsetPinSpec("forehead-fnirs", "Prefrontal fNIRS", 174, 86, 128, 74, "end", False),
            InsetPinSpec("eyes-visual", "Visual Entrain.", 174, 124, 128, 116, "end", False),
            InsetPinSpec("eyes-gaze", "Eye Gaze", 184, 134, 128, 158, "end", False),
            InsetPinSpec("nose-capnography", "Nasal EtCO2", 162, 168, 128, 200, "end", True),
            InsetPinSpec("mouth-breath", "Acoustic Breath", 170, 198, 128, 242, "end", False),
            InsetPinSpec("face-expression", "Facial Expression", 188, 224, 128, 284, "end", False),
            # Right column (7 pins, 42 px spacing: 32..284)
            InsetPinSpec("head-imu", "Head IMU", 262, 54, 332, 32, "start", False),
            InsetPinSpec("forehead-ppg", "Supraorbital PPG", 204, 82, 332, 74, "start", False),
            InsetPinSpec("eyes-pupillometry", "IR Pupillometry", 196, 128, 332, 116, "start", True),
            InsetPinSpec("ear-eeg", "In-Ear / cEEGrid", 266, 158, 332, 158, "start", True),
            InsetPinSpec("ears-audio", "Dichotic Audio", 258, 174, 332, 200, "start", False),
            InsetPinSpec(
                "ears-bone-conduction", "Bone Conduction", 248, 186, 332, 242, "start", True
            ),
            InsetPinSpec("jaw-semg", "Jaw / Trap sEMG", 242, 232, 332, 284, "start", True),
        ),
    ),
    InsetPlateSpec(
        id="thorax-epigastrium",
        title="Plate II · Thorax, Precordium, Diaphragm & Epigastrium (8 Sites)",
        short_title="Thorax & Epigastrium (8)",
        orientation="Anterior Coronal Cardiopulmonary & Visceral Cutaway",
        summary=(
            "Detailed thoracic and upper-abdominal plate mapping precordial ECG strap height, "
            "sternal SCG micro-accelerometry, Konno-Mead dual-band RIP belts, lateral "
            "heat-flux core temperature, tactile stem, and 0.05 Hz epigastric EGG."
        ),
        citation=(
            "Kligfield et al. (2007); Inan et al. (2015); Konno & Mead (1967); "
            "Niedermann et al. (2014); Wolpert et al. (2020)."
        ),
        # Anterior torso cutaway (x=154..306, y=24..298).
        outline_path=(
            "M204 24L204 42Q174 52 154 74L162 178Q174 220 170 296"
            "L290 296Q286 220 298 178L306 74Q286 52 256 42L256 24"
        ),
        # Clavicles, sternum + xiphoid, ribcage arcs, paired lungs, diaphragm dome, gastric antrum.
        internal_path=(
            "M222 50h16l-3 22l-3 76l-2 12l-2-12l-3-76z"
            "M166 56Q194 46 220 52M294 56Q266 46 240 52"
            "M172 78Q202 68 216 84M288 78Q258 68 244 84"
            "M168 104Q198 94 218 110M292 104Q262 94 242 110"
            "M168 132Q198 122 218 138M292 132Q262 122 242 138"
            "M172 162Q200 152 220 166M288 162Q260 152 240 166"
            "M166 184Q198 164 230 176Q262 164 294 184"
            "M224 196C252 192 270 214 256 238C244 254 214 252 210 232C208 216 216 202 224 196Z"
        ),
        # 4-chamber heart + aortic arch + vagal trunk descending to diaphragm & stomach.
        vessel_nerve_path=(
            "M224 94C244 86 264 102 258 126C252 144 234 156 222 150"
            "C210 140 208 110 224 94Z"
            "M232 92C224 72 246 72 240 94"
            "M226 42L224 176Q230 198 234 218"
        ),
        # ECG strap line, dual-band RIP thoracic/abdominal straps, and lateral CORE patch.
        accent_path=("M164 148Q230 158 296 148M170 206Q230 216 290 206M280 164h14v20h-14z"),
        pins=(
            # Left column (4 pins, 66 px spacing: 52..250)
            InsetPinSpec("chest-motion", "Chest Accel", 214, 88, 128, 52, "end", False),
            InsetPinSpec("chest-hr", "BLE Heart Rate", 198, 138, 128, 118, "end", False),
            InsetPinSpec("chest-breath", "Dual-Band RIP", 190, 208, 128, 184, "end", False),
            InsetPinSpec("body-tactile", "Tactile Stem", 204, 266, 128, 250, "end", False),
            # Right column (4 pins, 66 px spacing: 52..250)
            InsetPinSpec("chest-ecg", "ECG & IBI Strap", 252, 134, 332, 52, "start", False),
            InsetPinSpec("chest-scg", "Sternal SCG", 230, 152, 332, 118, "start", True),
            InsetPinSpec("core-temp", "Heat-Flux CORE", 287, 174, 332, 184, "start", True),
            InsetPinSpec("epigastrium-egg", "Epigastric EGG", 234, 232, 332, 250, "start", True),
        ),
    ),
    InsetPlateSpec(
        id="distal-ambient",
        title="Plate III · Palmar Hand, Wrist, Plantar Foot & Contactless Room (10 Sites)",
        short_title="Hand, Foot & Room (10)",
        orientation="Palmar / Plantar Extremities + Bedside Contactless Envelope",
        summary=(
            "Three-zone distal and ambient plate resolving palmar eccrine EDA, digital "
            "SpO2/haptics, volar wrist Peltier thermal and optical wearables, plantar "
            "baropodometry CoP sway, under-mattress BCG, 60 GHz radar, and room actuation."
        ),
        citation=(
            "Boucsein et al. (2012); Choi et al. (2020); Winter (1995); "
            "Pino et al. (2017); Rasch et al. (2007)."
        ),
        # Left-top: palmar hand & wrist; Left-bottom: plantar sole; Right: room/bed envelope.
        outline_path=(
            # Palmar hand + volar wrist (x=154..228, y=28..172)
            "M172 170L172 132Q156 120 156 96L158 76Q162 68 166 76L168 92"
            "L170 46Q174 36 178 46L180 80L184 36Q188 26 192 36L194 78"
            "L198 42Q202 32 206 42L206 82L212 58Q216 50 220 58L216 102"
            "Q218 122 206 132L206 170Z"
            # Plantar foot sole (x=162..220, y=190..294)
            "M188 192C206 192 218 208 216 228C214 246 206 258 206 274"
            "C206 288 198 294 188 294C176 294 170 286 172 272"
            "C174 256 164 240 166 220C168 202 176 192 188 192Z"
            # Right contactless bedroom + wall luminaire frame (x=242..312, y=34..290)
            "M244 34h66v256h-66z"
        ),
        # Palmar thenar/hypothenar pads, plantar metatarsal + heel CoP zones, mattress + radar.
        internal_path=(
            "M174 96a10 14 0 1 0 20 0a10 14 0 1 0-20 0"
            "M196 104a8 12 0 1 0 16 0a8 12 0 1 0-16 0"
            "M176 218a14 10 0 1 0 28 0a14 10 0 1 0-28 0"
            "M180 274a10 10 0 1 0 20 0a10 10 0 1 0-20 0"
            "M250 232h54v26h-54z"
            "M250 264h54v14h-54z"
        ),
        # Radial/ulnar palmar arterial arch, CoP sway ellipse, and 60 GHz radar cone.
        vessel_nerve_path=(
            "M180 170V126Q190 108 200 126V170"
            "M184 242a8 14 0 1 0 16 0a8 14 0 1 0-16 0"
            "M277 166L254 226M277 166L300 226"
            "M264 196Q277 204 290 196M258 212Q277 222 296 212"
        ),
        # Volar wrist Peltier pad, circadian lamp arc, and upper-arm CGM sensor ring.
        accent_path=(
            "M178 148h22v14h-22z"
            "M256 58Q277 44 298 58M264 68Q277 60 290 68"
            "M252 114a8 8 0 1 0 16 0a8 8 0 1 0-16 0"
        ),
        pins=(
            # Left column (5 pins, 56 px spacing: 44..268)
            InsetPinSpec("hands-haptics", "WebHID Haptics", 188, 52, 128, 44, "end", False),
            InsetPinSpec("hand-palmar-eda", "Palmar EDA / SpO2", 186, 98, 128, 100, "end", True),
            InsetPinSpec("wrist-emotibit", "Temp / EDA / PPG", 186, 136, 128, 156, "end", False),
            InsetPinSpec("wrist-thermal", "Peltier Thermal", 189, 155, 128, 212, "end", True),
            InsetPinSpec("feet-baropodometry", "Plantar CoP", 192, 242, 128, 268, "end", True),
            # Right column (5 pins, 56 px spacing: 44..268)
            InsetPinSpec(
                "room-ambient-actuation", "Light & Olfactory", 277, 62, 332, 44, "start", True
            ),
            InsetPinSpec("arm-glucose", "Upper-Arm CGM", 260, 114, 332, 100, "start", False),
            InsetPinSpec("wrist-wearables", "Wearables OAuth", 206, 136, 332, 156, "start", False),
            InsetPinSpec("wrist-apollo", "Apollo Vibro", 206, 162, 332, 212, "start", False),
            InsetPinSpec(
                "room-sleep-field", "BCG & 60GHz Radar", 277, 244, 332, 268, "start", True
            ),
        ),
    ),
)


def build_insets_payload(
    interfaces: Sequence[InterfaceSpec] = INTERFACE_SPECS,
) -> dict[str, object]:
    """Build the validated ``fluctara.sensory-insets.v1`` payload for ``sensory-data.js``."""

    payload: dict[str, object] = {
        "schema": INSETS_SCHEMA_VERSION,
        "disclaimer": INSETS_DISCLAIMER,
        "counts": {
            "whole_body": len(interfaces),
            "regional_and_ambient": len(REGIONAL_SITE_SPECS),
            "total_mapped": len(interfaces) + len(REGIONAL_SITE_SPECS),
            "plates": len(INSET_PLATES),
        },
        "reticles_front": [reticle.to_dict() for reticle in WHOLE_BODY_RETICLES],
        "plates": [plate.to_dict() for plate in INSET_PLATES],
        "regional_sites": [spec.to_inspector_dict() for spec in REGIONAL_SITE_SPECS],
    }
    validate_insets_payload(payload, interfaces=interfaces)
    return payload


def _validate_regional_sites(
    raw_sites: object,
    whole_body_ids: set[str],
) -> set[str]:
    if not isinstance(raw_sites, Sequence) or isinstance(raw_sites, str):
        raise ValueError("insets.regional_sites must be a sequence")
    seen_ids: set[str] = set()
    for item in raw_sites:
        if not isinstance(item, Mapping):
            raise ValueError("every insets.regional_sites entry must be a mapping")
        sid = str(item.get("id", ""))
        if not sid or sid in seen_ids or sid in whole_body_ids:
            raise ValueError(f"regional site id {sid!r} is empty, duplicate, or collides")
        if item.get("status") != "planned" or (
            item.get("catalog_status") != IntegrationStatus.NOT_INTEGRATED.value
        ):
            raise ValueError(f"regional site {sid!r} must stay honestly marked as planned")
        if not str(item.get("citation", "")).strip():
            raise ValueError(f"regional site {sid!r} requires a primary citation")
        seen_ids.add(sid)
    if len(seen_ids) != REGIONAL_SITE_COUNT:
        raise ValueError(
            f"expected exactly {REGIONAL_SITE_COUNT} regional sites, got {len(seen_ids)}"
        )
    return seen_ids


def _validate_plate_pins(
    plate_id: str,
    raw_pins: object,
    whole_body_ids: set[str],
    regional_ids: set[str],
) -> set[str]:
    if not isinstance(raw_pins, Sequence) or isinstance(raw_pins, str) or not raw_pins:
        raise ValueError(f"inset plate {plate_id!r} requires non-empty pins")
    covered: set[str] = set()
    side_ys: dict[str, list[float]] = {"end": [], "start": []}
    for pin in raw_pins:
        if not isinstance(pin, Mapping):
            raise ValueError(f"inset plate {plate_id!r} pin must be a mapping")
        sid = str(pin.get("site_id", ""))
        is_reg = bool(pin.get("is_regional"))
        expected_pool = regional_ids if is_reg else whole_body_ids
        if sid not in expected_pool:
            raise ValueError(f"inset plate {plate_id!r} pin references unknown site {sid!r}")
        x_val = pin.get("x")
        y_val = pin.get("y")
        ly_val = pin.get("ly")
        align = str(pin.get("align", ""))
        if (
            not isinstance(x_val, (int, float))
            or not isinstance(y_val, (int, float))
            or not isinstance(ly_val, (int, float))
            or not (140.0 <= float(x_val) <= 320.0)
            or not (16.0 <= float(y_val) <= 308.0)
            or align not in side_ys
        ):
            raise ValueError(f"inset plate {plate_id!r} pin {sid!r} geometry out of bounds")
        side_ys[align].append(float(ly_val))
        covered.add(sid)
    for align, ys in side_ys.items():
        ys_sorted = sorted(ys)
        for idx in range(len(ys_sorted) - 1):
            if ys_sorted[idx + 1] - ys_sorted[idx] < MIN_LABEL_VERTICAL_GAP:
                raise ValueError(
                    f"inset plate {plate_id!r} ({align}) label spacing < {MIN_LABEL_VERTICAL_GAP}"
                )
    return covered


def validate_insets_payload(
    payload: Mapping[str, object],
    *,
    interfaces: Sequence[InterfaceSpec] = INTERFACE_SPECS,
) -> None:
    """Refuse malformed schemas, missing sites, status inflation, or overlapping zoom pins."""

    if payload.get("schema") != INSETS_SCHEMA_VERSION:
        raise ValueError(f"insets.schema must equal {INSETS_SCHEMA_VERSION!r}")
    if "not a medical device" not in str(payload.get("disclaimer", "")).lower():
        raise ValueError("insets.disclaimer must state the non-medical limit explicitly")

    whole_body_ids = {spec.id for spec in interfaces}
    regional_ids = _validate_regional_sites(payload.get("regional_sites"), whole_body_ids)

    counts = payload.get("counts")
    if not isinstance(counts, Mapping) or counts.get("total_mapped") != (
        len(whole_body_ids) + len(regional_ids)
    ):
        raise ValueError("insets.counts.total_mapped must equal whole_body + regional_and_ambient")

    plates = payload.get("plates")
    if not isinstance(plates, Sequence) or isinstance(plates, str):
        raise ValueError("insets.plates must be a sequence")
    seen_plates: list[str] = []
    all_covered: set[str] = set()
    for plate in plates:
        if not isinstance(plate, Mapping):
            raise ValueError("every insets.plates entry must be a mapping")
        pid = str(plate.get("id", ""))
        if (
            not str(plate.get("outline_path", "")).strip()
            or not str(plate.get("citation", "")).strip()
        ):
            raise ValueError(f"inset plate {pid!r} requires non-empty outline_path and citation")
        all_covered.update(
            _validate_plate_pins(pid, plate.get("pins"), whole_body_ids, regional_ids)
        )
        seen_plates.append(pid)

    if tuple(seen_plates) != PLATE_ORDER:
        raise ValueError(f"insets.plates must match {PLATE_ORDER}, got {seen_plates}")
    expected_all = whole_body_ids | regional_ids
    if all_covered != expected_all:
        missing = sorted(expected_all - all_covered)
        raise ValueError(f"insets plates omit mapped sites: {missing}")
