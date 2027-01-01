# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Regional and contactless ambient anatomical site specifications
"""Define the 13 regional and ambient sensing/actuation sites expanding the 33-site atlas."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from fluctara.devices.catalog import IntegrationStatus
from tools.public_sensory_content import Direction, RuntimeDeviceEntry

InsetPlateId = Literal["cranial-auricular", "thorax-epigastrium", "distal-ambient"]

WHOLE_BODY_SITE_COUNT: Final[int] = 20
REGIONAL_SITE_COUNT: Final[int] = 13
TOTAL_MAPPED_SITE_COUNT: Final[int] = WHOLE_BODY_SITE_COUNT + REGIONAL_SITE_COUNT


@dataclass(frozen=True)
class RegionalSiteSpec:
    """One specialised regional or contactless ambient sensing/actuation interface."""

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
        modality="Nasal capnography (EtCO2 pacing advice)",
        direction="measures",
        short_label="Nasal EtCO2",
        wave_kind="capno",
        summary=(
            "A supplied end-tidal CO2 (EtCO2) reading below the default threshold of "
            "30 mmHg triggers an advisory limit on breathing pace. The calculation "
            "does not control a device or prevent hyperventilation."
        ),
        landmark_detail=(
            "Bilateral nasal prong sampling cannula seated at the anterior nares capturing "
            "alveolar plateau CO2 on every exhalation."
        ),
        note=(
            "Support for research capnographs is planned. Fluctara is not a "
            "clinical capnograph or medical alarm."
        ),
        citation=(
            "Meuret et al. (2008), Feedback of end-tidal pCO2 as a therapeutic approach for "
            "panic disorder, J. Psychiatr. Res. 42(7):560–568."
        ),
        planned_routes=(
            _planned(
                "Nonin RespSense / Masimo / Medtronic Microstream",
                "Planned local serial or LSL bridge for research capnography data.",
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
                "Planned local LSL stream for palmar electrodes. Boucsein et al. give "
                "0.5% NaCl as an example electrolyte concentration.",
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
