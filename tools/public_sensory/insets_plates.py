# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — High-magnification regional anatomical zoom plate definitions
"""Define the three collision-free 460x320 regional anatomical zoom SVG plates and reticles."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from tools.public_sensory.insets_sites import InsetPlateId

MIN_LABEL_VERTICAL_GAP: Final[float] = 22.0

PLATE_ORDER: Final[tuple[InsetPlateId, ...]] = (
    "cranial-auricular",
    "thorax-epigastrium",
    "distal-ambient",
)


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
        title="Plate III · Arm, Hand, Foot & Contactless Room (11 Sites)",
        short_title="Limbs & Room (11)",
        orientation="Palmar / Plantar Extremities + Bedside Contactless Envelope",
        summary=(
            "Limb and room sensors include surface EMG (placement varies), upper-arm CGM, "
            "palmar EDA, digital SpO2 and haptics, wrist thermal and optical wearables, plantar "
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
            # Right column (6 pins, minimum 28 px spacing: 44..268)
            InsetPinSpec(
                "room-ambient-actuation", "Light & Olfactory", 277, 62, 332, 44, "start", True
            ),
            InsetPinSpec("arm-glucose", "Upper-Arm CGM", 260, 114, 332, 100, "start", False),
            InsetPinSpec("surface-emg", "Surface EMG", 202, 118, 332, 128, "start", False),
            InsetPinSpec("wrist-wearables", "Wearables OAuth", 206, 136, 332, 156, "start", False),
            InsetPinSpec("wrist-apollo", "Apollo Vibro", 206, 162, 332, 212, "start", False),
            InsetPinSpec(
                "room-sleep-field", "BCG & 60GHz Radar", 277, 244, 332, 268, "start", True
            ),
        ),
    ),
)
