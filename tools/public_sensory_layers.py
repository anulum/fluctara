# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-layer physiological systems generator and validator for /sensory/
"""Generate deterministic 5-system physiological SVG layers for ``/sensory/``.

Every variant (``neutral``, ``female``, ``male``) receives anterior and posterior
SVG geometry for five primary-source-cited anatomical systems: cutaneous
receptors, central and autonomic nervous system (including cranial nerve X /
vagus), cardiopulmonary and arterial Pulse Transit Time conduit, surface
myography (sEMG & craniofacial artefact map), and skeletal/craniometric
landmarks.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from tools.public_sensory_figure import (
    AXIS_X,
    FIGURE_WIDTH_PARAMS,
    LANDMARK_Y,
    SOLE_Y,
    FigureVariantId,
    FigureWidthParams,
    _arm_contour,
    _tidy,
)

LayerSystemId = Literal["cutaneous", "nervous", "cardiovascular", "muscular", "skeletal"]
LayerModeId = Literal[
    "composite",
    "cutaneous",
    "nervous",
    "cardiovascular",
    "muscular",
    "skeletal",
    "all",
]

LAYERS_SCHEMA_VERSION: Final[str] = "fluctara.sensory-layers.v1"
LAYER_SYSTEM_ORDER: Final[tuple[LayerSystemId, ...]] = (
    "cutaneous",
    "nervous",
    "cardiovascular",
    "muscular",
    "skeletal",
)
LAYER_MODE_ORDER: Final[tuple[LayerModeId, ...]] = (
    "composite",
    "cutaneous",
    "nervous",
    "cardiovascular",
    "muscular",
    "skeletal",
    "all",
)
DEFAULT_LAYER_MODE: Final[LayerModeId] = "composite"
DEFAULT_BREATH_BPM: Final[float] = 6.0
DEFAULT_PULSE_BPM: Final[float] = 66.0
MAX_PULSE_OPACITY: Final[float] = 0.78
MAX_DIAPHRAGM_EXCURSION: Final[float] = 2.2
LAYERS_DISCLAIMER: Final[str] = (
    "Illustrative anatomical schematic for sensor-placement orientation only — "
    "Fluctara is not a medical device and does not perform clinical imaging or diagnosis."
)

_VARIANT_IDS: Final[tuple[FigureVariantId, ...]] = ("neutral", "female", "male")


@dataclass(frozen=True)
class AnatomicalLayerSpec:
    """Primary-source-cited specification for one toggleable physiological system."""

    id: LayerSystemId
    label: str
    short_label: str
    summary: str
    landmarks: tuple[str, ...]
    sensor_note: str
    citation: str

    def to_dict(self) -> dict[str, object]:
        """Serialise one physiological system definition."""

        return {
            "id": self.id,
            "label": self.label,
            "short_label": self.short_label,
            "summary": self.summary,
            "landmarks": list(self.landmarks),
            "sensor_note": self.sensor_note,
            "citation": self.citation,
        }


@dataclass(frozen=True)
class LayerModeSpec:
    """Interactive selector mode mapping onto one or more physiological systems."""

    id: LayerModeId
    label: str
    active_systems: tuple[LayerSystemId, ...]
    summary: str
    landmarks: tuple[str, ...]
    sensor_note: str
    citation: str

    def to_dict(self) -> dict[str, object]:
        """Serialise one layer-bar mode definition."""

        return {
            "id": self.id,
            "label": self.label,
            "active_systems": list(self.active_systems),
            "summary": self.summary,
            "landmarks": list(self.landmarks),
            "sensor_note": self.sensor_note,
            "citation": self.citation,
        }


ANATOMICAL_LAYERS: Final[tuple[AnatomicalLayerSpec, ...]] = (
    AnatomicalLayerSpec(
        id="cutaneous",
        label="Cutaneous & Receptor Density",
        short_label="Cutaneous",
        summary=(
            "Glabrous palmar and plantar skin, hairy-skin C-tactile afferent zones, "
            "eccrine sweat-gland electrodermal hotspots, and high-perfusion optical PPG windows."
        ),
        landmarks=(
            "Glabrous palmar / plantar zones",
            "C-tactile hairy-skin forearm & trunk",
            "Thenar / volar eccrine EDA peaks",
            "Supraorbital, pinna & radial PPG windows",
        ),
        sensor_note=(
            "Separates high-acuity glabrous mechanoreceptor sites and palmar eccrine "
            "conductance peaks from hairy-skin C-tactile stroking fields and optical PPG windows."
        ),
        citation=(
            "Vallbo, Olausson & Wessberg (1999), Unmyelinated afferents constitute a second "
            "system coding tactile stimuli of the human hairy skin, J. Neurophysiol. "
            "81(6):2753–2763, DOI 10.1152/jn.1999.81.6.2753; Fine et al. (2021), "
            "Biosensors 11(4):126, DOI 10.3390/bios11040126."
        ),
    ),
    AnatomicalLayerSpec(
        id="nervous",
        label="Central & Autonomic Nervous System (CNS & Vagus CN X)",
        short_label="CNS & Vagus",
        summary=(
            "Cerebral hemispheres, brainstem autonomic nuclei (NTS and locus coeruleus), "
            "bilateral cranial nerve X (vagus), auricular vagus (ABVN), sympathetic chain, "
            "and brachial/sciatic peripheral trunks."
        ),
        landmarks=(
            "Cerebral cortex & sulci",
            "Brainstem (NTS / locus coeruleus)",
            "Bilateral vagus nerve (CN X)",
            "Auricular branch (ABVN) at ear",
            "Paravertebral sympathetic chain (T1–L2)",
        ),
        sensor_note=(
            "Connects scalp EEG cortex and auricular vagal pathways to the sinoatrial cardiac "
            "plexus and diaphragm where 0.1 Hz respiratory sinus arrhythmia modulates vagal tone."
        ),
        citation=(
            "Berthoud & Neuhuber (2000), Functional and chemical anatomy of the afferent vagal "
            "system, Auton. Neurosci. 85(1–3):1–17, DOI 10.1016/S1566-0702(00)00215-0; "
            "Butt et al. (2020), J. Anat. 236(4):588–611, DOI 10.1111/joa.13122."
        ),
    ),
    AnatomicalLayerSpec(
        id="cardiovascular",
        label="Cardiopulmonary & Arterial Pulse Tree (PTT)",
        short_label="Vascular / PTT",
        summary=(
            "Four-chamber heart with sinoatrial (SA) pacemaker node, aortic arch, carotid "
            "baroreceptors, subclavian–brachial–radial–palmar arterial tree, bronchial tree, "
            "paired lungs, and thoracic diaphragm dome."
        ),
        landmarks=(
            "Four-chamber heart & SA node",
            "Aortic arch & carotid baroreceptors",
            "Subclavian → radial → palmar PTT tree",
            "Trachea, bronchial tree & lungs",
            "Thoracic diaphragm dome",
        ),
        sensor_note=(
            "Illustrates the arterial Pulse Transit Time conduit from cardiac R-peak "
            "depolarisation (chest ECG) to peripheral wrist and digital PPG arrival, plus "
            "respiratory mechanics."
        ),
        citation=(
            "Mukkamala et al. (2015), Toward Ubiquitous Blood Pressure Monitoring via Pulse "
            "Transit Time, IEEE Trans. Biomed. Eng. 62(8):1879–1901, "
            "DOI 10.1109/TBME.2015.2441951; Standring (2020), Gray's Anatomy, 42nd ed."
        ),
    ),
    AnatomicalLayerSpec(
        id="muscular",
        label="Surface Myography (sEMG) & Craniofacial Artefact Map",
        short_label="Muscular / sEMG",
        summary=(
            "Engraved anatomical muscle bellies and pennation direction lines across craniofacial, "
            "cervical, thoracic, dorsal, abdominal, and limb groups."
        ),
        landmarks=(
            "Temporalis & masseter (EEG EMG artefact)",
            "Frontalis & orbicularis oculi",
            "Sternocleidomastoid & pectoralis major",
            "Trapezius, latissimus & erector spinae",
            "Rectus abdominis, quadriceps & gastrocnemius",
        ),
        sensor_note=(
            "Highlights primary 20–200 Hz jaw-clench and brow myogenic artefact generators over "
            "scalp EEG alongside SENIAM surface myography placement bellies."
        ),
        citation=(
            "Hermens et al. (2000), Development of recommendations for SEMG sensors and sensor "
            "placement procedures (SENIAM), J. Electromyogr. Kinesiol. 10(5):361–374, "
            "DOI 10.1016/S1050-6411(00)00027-4; Muthukumaraswamy (2013), "
            "Front. Hum. Neurosci. 7:138, DOI 10.3389/fnhum.2013.00138."
        ),
    ),
    AnatomicalLayerSpec(
        id="skeletal",
        label="Skeletal & Craniometric Landmarks",
        short_label="Skeletal",
        summary=(
            "Cranial vault and craniometric points (nasion, vertex, inion, mastoid), clavicles, "
            "sternum and xiphoid, ribs 1–10, pelvic iliac crest, limb bones, and C7–sacrum column."
        ),
        landmarks=(
            "Nasion, vertex, inion & mastoid",
            "Clavicles, sternum & xiphoid process",
            "Ribs 1–10 & costal margin",
            "Iliac crest (ASIS/PSIS) & ulnar styloid",
            "C7 vertebra prominens & T1–L5 spine",
        ),
        sensor_note=(
            "Supplies palpable osseous fiducials for repeatable 10–20 EEG measurement, xiphoid "
            "chest-strap placement, distal wrist PPG clearance, and dorsal spinal reference."
        ),
        citation=(
            "Jasper (1958), The ten-twenty electrode system of the International Federation, "
            "Electroencephalogr. Clin. Neurophysiol. 10:371–375; Wu et al. (2002, 2005), "
            "ISB joint coordinate standards, J. Biomech. 35(4):543–548."
        ),
    ),
)

_LAYERS_BY_ID: Final[Mapping[LayerSystemId, AnatomicalLayerSpec]] = {
    spec.id: spec for spec in ANATOMICAL_LAYERS
}

LAYER_MODES: Final[tuple[LayerModeSpec, ...]] = (
    LayerModeSpec(
        id="composite",
        label="Composite",
        active_systems=("cardiovascular", "nervous", "skeletal"),
        summary=(
            "Balanced clinical baseline combining cardiopulmonary pulse mechanics, vagal autonomic "
            "pathways, and osseous sensor landmarks without obscuring body-site markers."
        ),
        landmarks=(
            "Cardiopulmonary & PTT tree",
            "Cranial nerve X (vagus)",
            "Skeletal sensor fiducials",
            "Live diaphragm & pulse cadence",
        ),
        sensor_note=(
            "Default reference atlas view. Switch to any individual physiological system below to "
            "inspect receptor density, cranial EMG artefacts, arterial routing, or bone landmarks."
        ),
        citation=(
            "Standring (2020), Gray's Anatomy, 42nd ed.; Berthoud & Neuhuber (2000), "
            "Auton. Neurosci. 85(1–3):1–17; Mukkamala et al. (2015), IEEE TBME 62(8)."
        ),
    ),
    *(
        LayerModeSpec(
            id=spec.id,
            label=spec.short_label,
            active_systems=(spec.id,),
            summary=spec.summary,
            landmarks=spec.landmarks,
            sensor_note=spec.sensor_note,
            citation=spec.citation,
        )
        for spec in ANATOMICAL_LAYERS
    ),
    LayerModeSpec(
        id="all",
        label="All 5 Systems",
        active_systems=LAYER_SYSTEM_ORDER,
        summary=(
            "Simultaneous overlay of cutaneous receptors, CNS/vagus, cardiopulmonary PTT tree, "
            "surface musculature, and skeletal fiducials for full cross-system comparison."
        ),
        landmarks=(
            "Cutaneous & EDA",
            "CNS & Vagus CN X",
            "Vascular / PTT",
            "Muscular / sEMG",
            "Skeletal fiducials",
        ),
        sensor_note=(
            "Shows how optical, electrical, acoustic, and mechanical sensor sites intersect "
            "cutaneous, neural, vascular, myogenic, and osseous tissue layers at once."
        ),
        citation=(
            "Vallbo et al. (1999); Berthoud & Neuhuber (2000); Mukkamala et al. (2015); "
            "Hermens et al. (2000); Jasper (1958)."
        ),
    ),
)


def _mirror(fmt: Callable[[int], str]) -> str:
    return fmt(1) + fmt(-1)


def _build_cutaneous(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, str], dict[str, str]]:
    """Build anterior and posterior cutaneous receptor, EDA hotspot, and PPG window paths."""

    c_w = params.chest
    y = LANDMARK_Y
    ax = AXIS_X
    wrist = arm["W"]
    knuckle = arm["K"]
    tip = arm["T"]
    forearm = arm["F"]
    palm_x = (knuckle[0] + tip[0]) / 2.0 - 1.5
    palm_y = (knuckle[1] + tip[1]) / 2.0 - 4.0

    zones_front = _tidy(
        # Hairy-skin C-tactile afferent territories on bilateral forearms and anterior trunk.
        _mirror(
            lambda s: (
                f"M{ax + s * (forearm[0] - 8):.1f} {forearm[1] - 18:.1f}"
                f"Q{ax + s * (forearm[0] + 7):.1f} {forearm[1]:.1f} "
                f"{ax + s * (wrist[0] - 3):.1f} {wrist[1] - 12:.1f}"
                f"L{ax + s * (wrist[0] - 10):.1f} {wrist[1] - 10:.1f}"
                f"Q{ax + s * (forearm[0] - 10):.1f} {forearm[1] + 2:.1f} "
                f"{ax + s * (forearm[0] - 8):.1f} {forearm[1] - 18:.1f}Z"
            )
        )
        + (
            f"M{ax - c_w + 18:.1f} {y['shoulder'] + 24:.1f}"
            f"Q{ax:.1f} {y['shoulder'] + 16:.1f} {ax + c_w - 18:.1f} {y['shoulder'] + 24:.1f}"
            f"L{ax + c_w - 22:.1f} {y['navel'] + 28:.1f}"
            f"Q{ax:.1f} {y['navel'] + 36:.1f} {ax - c_w + 22:.1f} {y['navel'] + 28:.1f}Z"
        )
    )
    hotspots_front = _tidy(
        # Glabrous palmar eccrine sweat-gland EDA peaks, plantar pads, and supraorbital forehead.
        _mirror(
            lambda s: (
                f"M{ax + s * palm_x - 7:.1f} {palm_y:.1f}a7 11 0 1 0 14 0a7 11 0 1 0-14 0"
                f"M{ax + s * 22 - 6:.1f} {SOLE_Y - 8:.1f}a6 4 0 1 0 12 0a6 4 0 1 0-12 0"
            )
        )
        + f"M{ax - 17:.1f} {y['vertex'] + 24:.1f}a17 6 0 1 0 34 0a17 6 0 1 0-34 0"
    )
    ppg_front = _tidy(
        # Optical PPG perfusion windows: forehead, pinnae/tragi, radial wrists, volar fingertips.
        f"M{ax + 8:.1f} {y['vertex'] + 24:.1f}a6 4 0 1 0 12 0a6 4 0 1 0-12 0"
        + _mirror(
            lambda s: (
                f"M{ax + s * 34 - 3:.1f} {y['nose'] + 4:.1f}a3 5 0 1 0 6 0a3 5 0 1 0-6 0"
                f"M{ax + s * wrist[0] - 5:.1f} {wrist[1]:.1f}a5 5 0 1 0 10 0a5 5 0 1 0-10 0"
                f"M{ax + s * tip[0] - 3.5:.1f} {tip[1] - 4:.1f}a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0-7 0"
            )
        )
    )

    zones_back = _tidy(
        # Dorsal C-tactile hairy-skin field across scapular, thoracic, lumbar back & dorsal arms.
        f"M{ax - c_w + 14:.1f} {y['shoulder'] + 16:.1f}"
        f"Q{ax:.1f} {y['shoulder'] + 10:.1f} {ax + c_w - 14:.1f} {y['shoulder'] + 16:.1f}"
        f"L{ax + c_w - 20:.1f} {y['iliac'] - 4:.1f}"
        f"Q{ax:.1f} {y['iliac'] + 8:.1f} {ax - c_w + 20:.1f} {y['iliac'] - 4:.1f}Z"
        + _mirror(
            lambda s: (
                f"M{ax + s * (forearm[0] - 6):.1f} {forearm[1] - 14:.1f}"
                f"Q{ax + s * (forearm[0] + 6):.1f} {forearm[1] + 2:.1f} "
                f"{ax + s * (wrist[0] - 2):.1f} {wrist[1] - 10:.1f}"
            )
        )
    )
    hotspots_back = _tidy(
        # Posterior heel/sole pads and palmar edge wrap.
        _mirror(
            lambda s: (
                f"M{ax + s * 20 - 5:.1f} {SOLE_Y - 7:.1f}a5 4 0 1 0 10 0a5 4 0 1 0-10 0"
                f"M{ax + s * palm_x - 6:.1f} {palm_y:.1f}a6 9 0 1 0 12 0a6 9 0 1 0-12 0"
            )
        )
    )
    ppg_back = _tidy(
        _mirror(
            lambda s: (
                f"M{ax + s * 34 - 3:.1f} {y['nose'] + 4:.1f}a3 5 0 1 0 6 0a3 5 0 1 0-6 0"
                f"M{ax + s * wrist[0] - 5:.1f} {wrist[1]:.1f}a5 5 0 1 0 10 0a5 5 0 1 0-10 0"
            )
        )
    )
    return (
        {"zones": zones_front, "hotspots": hotspots_front, "ppg_windows": ppg_front},
        {"zones": zones_back, "hotspots": hotspots_back, "ppg_windows": ppg_back},
    )


def _build_nervous(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, str], dict[str, str]]:
    """Build anterior and posterior CNS, vagus (CN X), sympathetic chain, and peripheral paths."""

    s_w = params.shoulder
    lw = params.leg
    y = LANDMARK_Y
    ax = AXIS_X
    joint = arm["J"]
    elbow = arm["E"]
    wrist = arm["W"]
    knuckle = arm["K"]

    cns_front = _tidy(
        # Paired cerebral hemispheres with central/frontal sulci and brainstem (NTS / LC).
        _mirror(
            lambda s: (
                f"M{ax + s * 2:.1f} {y['vertex'] + 8:.1f}"
                f"C{ax + s * 24:.1f} {y['vertex'] + 6:.1f} "
                f"{ax + s * 27:.1f} {y['eye'] - 2:.1f} "
                f"{ax + s * 14:.1f} {y['eye'] + 10:.1f}"
                f"Q{ax + s * 5:.1f} {y['eye'] + 12:.1f} "
                f"{ax + s * 2:.1f} {y['vertex'] + 8:.1f}"
                f"M{ax + s * 7:.1f} {y['vertex'] + 16:.1f}"
                f"Q{ax + s * 16:.1f} {y['vertex'] + 20:.1f} "
                f"{ax + s * 19:.1f} {y['eye'] - 4:.1f}"
                f"M{ax + s * 6:.1f} {y['vertex'] + 27:.1f}"
                f"Q{ax + s * 15:.1f} {y['eye'] - 2:.1f} "
                f"{ax + s * 12:.1f} {y['eye'] + 6:.1f}"
            )
        )
        + f"M{ax:.1f} {y['eye'] + 8:.1f}V{y['neck'] + 16:.1f}"
        + f"M{ax - 3.5:.1f} {y['nose'] + 2:.1f}a3.5 5 0 1 0 7 0a3.5 5 0 1 0-7 0"
    )
    vagus_front = _tidy(
        # Bilateral cranial nerve X (vagus) from brainstem through carotid sheath to SA cardiac
        # plexus, pulmonary plexus, diaphragm esophageal hiatus, celiac/enteric plexus, plus ABVN.
        _mirror(
            lambda s: (
                f"M{ax + s * 4:.1f} {y['nose'] + 6:.1f}"
                f"Q{ax + s * 19:.1f} {y['nose'] + 4:.1f} {ax + s * 33:.1f} {y['nose'] + 4:.1f}"
                f"M{ax + s * 5:.1f} {y['nose'] + 8:.1f}"
                f"C{ax + s * 11:.1f} {y['neck'] + 8:.1f} "
                f"{ax + s * 10:.1f} {y['shoulder'] + 10:.1f} "
                f"{ax + s * 8:.1f} {y['nipple'] + 2:.1f}"
                f"C{ax + s * 7:.1f} {y['xiphoid'] - 10:.1f} "
                f"{ax + s * 5:.1f} {y['xiphoid'] + 8:.1f} "
                f"{ax + s * 7:.1f} {y['waist'] + 4:.1f}"
                f"Q{ax + s * 14:.1f} {y['navel'] + 14:.1f} "
                f"{ax + s * 9:.1f} {y['iliac'] - 4:.1f}"
                f"M{ax + s * 8:.1f} {y['nipple'] + 2:.1f}"
                f"Q{ax + s * 18:.1f} {y['nipple'] + 10:.1f} "
                f"{ax + s * 22:.1f} {y['axilla'] + 20:.1f}"
            )
        )
        # Cardiac vagal branch into SA node on anatomical right / visual right-of-midline heart.
        + (
            f"M{ax + 8:.1f} {y['nipple'] + 2:.1f}"
            f"Q{ax + 12:.1f} {y['nipple'] + 12:.1f} {ax + 14:.1f} {y['nipple'] + 14:.1f}"
        )
    )
    peripheral_front = _tidy(
        # Brachial plexus into median/ulnar nerves and femoral nerve branch.
        _mirror(
            lambda s: (
                f"M{ax + s * 6:.1f} {y['neck'] + 12:.1f}"
                f"Q{ax + s * (s_w * 0.48):.1f} {y['shoulder'] + 8:.1f} "
                f"{ax + s * joint[0]:.1f} {joint[1] + 6:.1f}"
                f"L{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * wrist[0]:.1f} {wrist[1]:.1f}"
                f"L{ax + s * knuckle[0]:.1f} {knuckle[1] + 8:.1f}"
                f"M{ax + s * 12:.1f} {y['iliac'] + 14:.1f}"
                f"Q{ax + s * (26 * lw):.1f} {y['crotch'] + 38:.1f} "
                f"{ax + s * (24 * lw):.1f} {y['knee'] - 10:.1f}"
            )
        )
    )

    cns_back = _tidy(
        # Occipital cortex, cerebellum lobes, and full dorsal spinal cord C1-L2 + cauda equina.
        _mirror(
            lambda s: (
                f"M{ax + s * 2:.1f} {y['vertex'] + 10:.1f}"
                f"C{ax + s * 24:.1f} {y['vertex'] + 10:.1f} "
                f"{ax + s * 26:.1f} {y['eye'] + 6:.1f} "
                f"{ax + s * 14:.1f} {y['eye'] + 14:.1f}"
                f"M{ax + s * 3:.1f} {y['eye'] + 14:.1f}"
                f"Q{ax + s * 16:.1f} {y['eye'] + 18:.1f} "
                f"{ax + s * 12:.1f} {y['nose'] + 8:.1f}"
                f"Q{ax + s * 5:.1f} {y['nose'] + 10:.1f} {ax + s * 2:.1f} {y['eye'] + 14:.1f}"
            )
        )
        + f"M{ax:.1f} {y['nose'] + 6:.1f}V{y['iliac'] + 6:.1f}"
    )
    sympathetic_back = _tidy(
        # Bilateral paravertebral sympathetic ganglion chains (T1-L2) with segmental rami.
        _mirror(
            lambda s: (
                f"M{ax + s * 12:.1f} {y['shoulder'] + 4:.1f}"
                f"Q{ax + s * 13:.1f} {y['xiphoid']:.1f} "
                f"{ax + s * 11:.1f} {y['iliac'] - 8:.1f}"
                + "".join(
                    f"M{ax + s * 12:.1f} {yy:.1f}a1.8 1.8 0 1 0 0.1 0.1"
                    for yy in range(int(y["shoulder"] + 12), int(y["iliac"] - 10), 22)
                )
            )
        )
    )
    peripheral_back = _tidy(
        # Dorsal brachial roots and lumbosacral sciatic-tibial trunks descending through calves.
        _mirror(
            lambda s: (
                f"M{ax + s * 4:.1f} {y['shoulder'] - 4:.1f}"
                f"Q{ax + s * (s_w * 0.50):.1f} {y['shoulder'] + 6:.1f} "
                f"{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * wrist[0]:.1f} {wrist[1]:.1f}"
                f"M{ax + s * 6:.1f} {y['iliac'] + 6:.1f}"
                f"Q{ax + s * (26 * lw):.1f} {y['hip'] + 2:.1f} "
                f"{ax + s * (25 * lw):.1f} {y['knee'] + 2:.1f}"
                f"L{ax + s * (23 * lw):.1f} {y['calf'] + 24:.1f}"
                f"L{ax + s * (21 * lw):.1f} {y['ankle']:.1f}"
            )
        )
    )
    return (
        {"cns": cns_front, "vagus": vagus_front, "peripheral": peripheral_front},
        {"cns": cns_back, "sympathetic": sympathetic_back, "peripheral": peripheral_back},
    )


def _build_cardiovascular(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, object], dict[str, str]]:
    """Build cardiopulmonary organs, arterial Pulse Transit Time tree, and pulse tracks."""

    s_w = params.shoulder
    c_w = params.chest
    lw = params.leg
    y = LANDMARK_Y
    ax = AXIS_X
    joint = arm["J"]
    mid_upper = arm["Mu"]
    elbow = arm["E"]
    forearm = arm["F"]
    wrist = arm["W"]
    knuckle = arm["K"]
    tip = arm["T"]

    lungs_front = _tidy(
        _mirror(
            lambda s: (
                f"M{ax + s * 9:.1f} {y['shoulder'] + 12:.1f}"
                f"C{ax + s * (c_w - 16):.1f} {y['shoulder'] + 8:.1f} "
                f"{ax + s * (c_w - 5):.1f} {y['axilla'] + 18:.1f} "
                f"{ax + s * (c_w - 7):.1f} {y['xiphoid'] + 2:.1f}"
                f"Q{ax + s * 32:.1f} {y['xiphoid'] + 12:.1f} "
                f"{ax + s * 12:.1f} {y['xiphoid'] - 1:.1f}Z"
            )
        )
    )
    bronchi_front = _tidy(
        f"M{ax:.1f} {y['neck'] + 8:.1f}V{y['shoulder'] + 34:.1f}"
        + _mirror(
            lambda s: (
                f"M{ax:.1f} {y['shoulder'] + 34:.1f}"
                f"Q{ax + s * 14:.1f} {y['axilla'] - 4:.1f} {ax + s * 24:.1f} {y['axilla'] + 10:.1f}"
                f"M{ax + s * 18:.1f} {y['axilla'] + 2:.1f}"
                f"L{ax + s * 28:.1f} {y['axilla'] - 4:.1f}"
                f"M{ax + s * 24:.1f} {y['axilla'] + 10:.1f}"
                f"L{ax + s * 32:.1f} {y['xiphoid'] - 10:.1f}"
            )
        )
    )
    diaphragm_front = _tidy(
        f"M{ax - c_w + 7:.1f} {y['xiphoid'] + 10:.1f}"
        f"Q{ax - 24:.1f} {y['xiphoid'] - 10:.1f} {ax:.1f} {y['xiphoid'] + 3:.1f}"
        f"Q{ax + 24:.1f} {y['xiphoid'] - 10:.1f} {ax + c_w - 7:.1f} {y['xiphoid'] + 10:.1f}"
    )
    heart_front = _tidy(
        # Four-chamber anatomical heart silhouette + interventricular septum hint.
        f"M{ax - 5:.1f} {y['nipple'] - 8:.1f}"
        f"C{ax + 12:.1f} {y['nipple'] - 16:.1f} {ax + 28:.1f} {y['nipple'] - 2:.1f} "
        f"{ax + 22:.1f} {y['nipple'] + 16:.1f}"
        f"C{ax + 17:.1f} {y['nipple'] + 30:.1f} {ax + 6:.1f} {y['nipple'] + 37:.1f} "
        f"{ax - 4:.1f} {y['nipple'] + 38:.1f}"
        f"C{ax - 14:.1f} {y['nipple'] + 30:.1f} {ax - 18:.1f} {y['nipple'] + 12:.1f} "
        f"{ax - 5:.1f} {y['nipple'] - 8:.1f}Z"
        f"M{ax - 2:.1f} {y['nipple'] + 4:.1f}"
        f"Q{ax + 8:.1f} {y['nipple'] + 14:.1f} {ax + 12:.1f} {y['nipple'] + 28:.1f}"
    )
    sa_node = [round(ax - 7.0, 1), round(y["nipple"] + 1.0, 1)]

    aorta_top_y = y["shoulder"] + 22
    arteries_front = _tidy(
        # Aortic arch, descending aorta, bilateral carotids + carotid sinuses, subclavian-brachial-
        # radial/ulnar-palmar arterial tree, and iliac-femoral-popliteal-posterior tibial arteries.
        f"M{ax + 1:.1f} {y['nipple'] - 6:.1f}"
        f"C{ax - 10:.1f} {aorta_top_y:.1f} {ax + 12:.1f} {aorta_top_y:.1f} "
        f"{ax + 4:.1f} {y['nipple'] + 8:.1f}"
        f"L{ax + 2:.1f} {y['iliac'] - 4:.1f}"
        + _mirror(
            lambda s: (
                # Common carotid artery + carotid sinus baroreceptor expansion.
                f"M{ax + s * 5:.1f} {aorta_top_y + 4:.1f}"
                f"Q{ax + s * 10:.1f} {y['neck'] + 8:.1f} {ax + s * 11:.1f} {y['chin'] - 4:.1f}"
                f"Q{ax + s * 14:.1f} {y['mouth']:.1f} {ax + s * 16:.1f} {y['eye'] + 6:.1f}"
                # Subclavian -> axillary -> brachial -> radial -> palmar arch -> digital artery.
                f"M{ax + s * 6:.1f} {aorta_top_y + 6:.1f}"
                f"Q{ax + s * (s_w * 0.45):.1f} {y['shoulder'] + 6:.1f} "
                f"{ax + s * joint[0]:.1f} {joint[1] + 8:.1f}"
                f"L{ax + s * mid_upper[0]:.1f} {mid_upper[1]:.1f}"
                f"L{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * (forearm[0] + 3):.1f} {forearm[1]:.1f}"
                f"L{ax + s * (wrist[0] + 2):.1f} {wrist[1]:.1f}"
                f"Q{ax + s * knuckle[0]:.1f} {knuckle[1] + 6:.1f} "
                f"{ax + s * tip[0]:.1f} {tip[1] - 6:.1f}"
                # Ulnar companion branch.
                f"M{ax + s * elbow[0]:.1f} {elbow[1] + 2:.1f}"
                f"L{ax + s * (forearm[0] - 4):.1f} {forearm[1] + 2:.1f}"
                f"L{ax + s * (wrist[0] - 3):.1f} {wrist[1] + 1:.1f}"
                # Iliac -> femoral -> popliteal -> tibial arterial trunk.
                f"M{ax + 2:.1f} {y['iliac'] - 4:.1f}"
                f"Q{ax + s * (22 * lw):.1f} {y['hip']:.1f} "
                f"{ax + s * (25 * lw):.1f} {y['crotch'] + 42:.1f}"
                f"L{ax + s * (23 * lw):.1f} {y['knee']:.1f}"
                f"L{ax + s * (24 * lw):.1f} {y['calf'] + 18:.1f}"
                f"L{ax + s * (22 * lw):.1f} {y['ankle']:.1f}"
            )
        )
    )

    def _round_track(points: Sequence[tuple[float, float]]) -> list[list[float]]:
        return [[round(px, 1), round(py, 1)] for px, py in points]

    # Deterministic arterial pulse-wave propagation polylines (SA/aortic root -> radial/digital
    # bilateral arms + carotid baroreceptor branch) for live PTT visualisation.
    pulse_tracks_front: list[list[list[float]]] = [
        _round_track(
            (
                (ax + 1.0, y["nipple"] - 4.0),
                (ax + 6.0, aorta_top_y + 6.0),
                (ax + s_w * 0.45, y["shoulder"] + 7.0),
                (ax + joint[0], joint[1] + 8.0),
                (ax + mid_upper[0], mid_upper[1]),
                (ax + elbow[0], elbow[1]),
                (ax + forearm[0] + 3.0, forearm[1]),
                (ax + wrist[0] + 2.0, wrist[1]),
                (ax + knuckle[0], knuckle[1] + 6.0),
                (ax + tip[0], tip[1] - 6.0),
            )
        ),
        _round_track(
            (
                (ax - 1.0, y["nipple"] - 4.0),
                (ax - 6.0, aorta_top_y + 6.0),
                (ax - s_w * 0.45, y["shoulder"] + 7.0),
                (ax - joint[0], joint[1] + 8.0),
                (ax - mid_upper[0], mid_upper[1]),
                (ax - elbow[0], elbow[1]),
                (ax - (forearm[0] + 3.0), forearm[1]),
                (ax - (wrist[0] + 2.0), wrist[1]),
                (ax - knuckle[0], knuckle[1] + 6.0),
                (ax - tip[0], tip[1] - 6.0),
            )
        ),
        _round_track(
            (
                (ax + 1.0, y["nipple"] - 4.0),
                (ax + 5.0, aorta_top_y + 4.0),
                (ax + 10.0, y["neck"] + 8.0),
                (ax + 11.0, y["chin"] - 4.0),
                (ax + 15.0, y["eye"] + 8.0),
            )
        ),
    ]

    lungs_back = _tidy(
        _mirror(
            lambda s: (
                f"M{ax + s * 10:.1f} {y['shoulder'] + 14:.1f}"
                f"C{ax + s * (c_w - 14):.1f} {y['shoulder'] + 12:.1f} "
                f"{ax + s * (c_w - 4):.1f} {y['axilla'] + 24:.1f} "
                f"{ax + s * (c_w - 8):.1f} {y['xiphoid'] + 8:.1f}"
                f"Q{ax + s * 30:.1f} {y['xiphoid'] + 16:.1f} "
                f"{ax + s * 10:.1f} {y['xiphoid'] + 4:.1f}Z"
            )
        )
    )
    arteries_back = _tidy(
        f"M{ax - 2:.1f} {y['shoulder'] + 24:.1f}V{y['iliac'] - 2:.1f}"
        + _mirror(
            lambda s: (
                f"M{ax + s * 5:.1f} {y['shoulder'] + 20:.1f}"
                f"Q{ax + s * (s_w * 0.50):.1f} {y['shoulder'] + 10:.1f} "
                f"{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * wrist[0]:.1f} {wrist[1]:.1f}"
                f"M{ax - 2:.1f} {y['iliac'] - 2:.1f}"
                f"Q{ax + s * (24 * lw):.1f} {y['hip'] + 2:.1f} "
                f"{ax + s * (24 * lw):.1f} {y['knee'] + 2:.1f}"
                f"L{ax + s * (23 * lw):.1f} {y['ankle'] - 2:.1f}"
            )
        )
    )
    return (
        {
            "lungs": lungs_front,
            "bronchi": bronchi_front,
            "diaphragm": diaphragm_front,
            "heart": heart_front,
            "sa_node": sa_node,
            "arteries": arteries_front,
            "pulse_tracks": pulse_tracks_front,
        },
        {"lungs": lungs_back, "arteries": arteries_back},
    )


def _build_muscular(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, str], dict[str, str]]:
    """Build anterior and posterior sEMG muscle bellies, fiber lines, and EEG EMG artefact zones."""

    s_w = params.shoulder
    c_w = params.chest
    w_w = params.waist
    h_w = params.hip
    nk = params.neck
    lw = params.leg
    y = LANDMARK_Y
    ax = AXIS_X
    joint = arm["J"]
    mid_upper = arm["Mu"]
    elbow = arm["E"]
    forearm = arm["F"]
    wrist = arm["W"]

    bellies_front = _tidy(
        _mirror(
            lambda s: (
                # Sternocleidomastoid, deltoid cap, pectoralis major fan, biceps/forearm flexor,
                # rectus abdominis segments, external oblique, quadriceps, and tibialis anterior.
                f"M{ax + s * (nk + 2):.1f} {y['chin'] - 2:.1f}"
                f"L{ax + s * 7:.1f} {y['shoulder'] - 4:.1f}"
                f"M{ax + s * (s_w - 22):.1f} {y['shoulder'] + 1:.1f}"
                f"Q{ax + s * (s_w + 1):.1f} {y['shoulder'] + 20:.1f} "
                f"{ax + s * (mid_upper[0] - 4):.1f} {mid_upper[1] - 12:.1f}"
                f"M{ax + s * 6:.1f} {y['shoulder'] + 8:.1f}"
                f"Q{ax + s * (c_w - 10):.1f} {y['shoulder'] + 12:.1f} "
                f"{ax + s * (c_w - 4):.1f} {y['axilla'] + 10:.1f}"
                f"Q{ax + s * (c_w * 0.45):.1f} {y['nipple'] + 20:.1f} "
                f"{ax + s * 6:.1f} {y['nipple'] + 14:.1f}Z"
                f"M{ax + s * (joint[0] + 2):.1f} {joint[1] + 20:.1f}"
                f"Q{ax + s * (mid_upper[0] + 4):.1f} {mid_upper[1] + 10:.1f} "
                f"{ax + s * elbow[0]:.1f} {elbow[1] - 6:.1f}"
                f"M{ax + s * elbow[0]:.1f} {elbow[1] + 4:.1f}"
                f"Q{ax + s * (forearm[0] + 4):.1f} {forearm[1]:.1f} "
                f"{ax + s * wrist[0]:.1f} {wrist[1] - 8:.1f}"
                f"M{ax + s * 4:.1f} {y['xiphoid'] + 10:.1f}"
                f"L{ax + s * 19:.1f} {y['xiphoid'] + 14:.1f}"
                f"Q{ax + s * 20:.1f} {y['navel'] + 12:.1f} {ax + s * 13:.1f} {y['hip'] - 6:.1f}"
                f"L{ax + s * 4:.1f} {y['hip'] - 2:.1f}Z"
                f"M{ax + s * (c_w - 6):.1f} {y['xiphoid'] + 12:.1f}"
                f"Q{ax + s * (w_w - 3):.1f} {y['waist'] + 6:.1f} "
                f"{ax + s * (h_w - 14):.1f} {y['iliac'] + 8:.1f}"
                f"M{ax + s * (26 * lw):.1f} {y['crotch'] + 18:.1f}"
                f"Q{ax + s * (40 * lw):.1f} {y['knee'] - 64:.1f} "
                f"{ax + s * (33 * lw):.1f} {y['knee'] - 14:.1f}"
                f"Q{ax + s * (20 * lw):.1f} {y['knee'] - 16:.1f} "
                f"{ax + s * (16 * lw):.1f} {y['knee'] - 56:.1f}Z"
                f"M{ax + s * (28 * lw):.1f} {y['knee'] + 14:.1f}"
                f"Q{ax + s * (36 * lw):.1f} {y['calf'] + 6:.1f} "
                f"{ax + s * (24 * lw):.1f} {y['ankle'] - 10:.1f}"
            )
        )
    )
    fibers_front = _tidy(
        _mirror(
            lambda s: (
                # Pectoral striation lines, tendinous rectus inscriptions, and quadriceps pennation.
                f"M{ax + s * 9:.1f} {y['shoulder'] + 18:.1f}"
                f"L{ax + s * (c_w - 8):.1f} {y['axilla'] + 4:.1f}"
                f"M{ax + s * 9:.1f} {y['nipple'] + 2:.1f}"
                f"L{ax + s * (c_w - 6):.1f} {y['axilla'] + 10:.1f}"
                f"M{ax + s * 5:.1f} {y['xiphoid'] + 28:.1f}h{s * 13:.1f}"
                f"M{ax + s * 5:.1f} {y['waist'] + 4:.1f}h{s * 13:.1f}"
                f"M{ax + s * 5:.1f} {y['navel'] + 18:.1f}h{s * 11:.1f}"
                f"M{ax + s * (26 * lw):.1f} {y['crotch'] + 34:.1f}"
                f"L{ax + s * (26 * lw):.1f} {y['knee'] - 18:.1f}"
            )
        )
    )
    # Craniofacial myogenic artefact sources (frontalis, temporalis, masseter).
    artefact_front = _tidy(
        f"M{ax - 18:.1f} {y['vertex'] + 22:.1f}"
        f"Q{ax:.1f} {y['vertex'] + 16:.1f} {ax + 18:.1f} {y['vertex'] + 22:.1f}"
        f"Q{ax:.1f} {y['eye'] - 8:.1f} {ax - 18:.1f} {y['vertex'] + 22:.1f}Z"
        + _mirror(
            lambda s: (
                # Temporalis fan over temples and masseter over jaw angle (20-200 Hz EEG EMG noise).
                f"M{ax + s * 22:.1f} {y['vertex'] + 24:.1f}"
                f"Q{ax + s * 31:.1f} {y['eye'] - 6:.1f} {ax + s * 28:.1f} {y['eye'] + 8:.1f}"
                f"Q{ax + s * 21:.1f} {y['eye'] + 2:.1f} {ax + s * 22:.1f} {y['vertex'] + 24:.1f}Z"
                f"M{ax + s * 18:.1f} {y['nose'] + 2:.1f}"
                f"L{ax + s * 28:.1f} {y['nose'] + 6:.1f}"
                f"L{ax + s * 22:.1f} {y['chin'] - 8:.1f}"
                f"L{ax + s * 14:.1f} {y['mouth'] + 4:.1f}Z"
            )
        )
    )

    bellies_back = _tidy(
        _mirror(
            lambda s: (
                # Upper/middle/lower trapezius diamond, latissimus dorsi sweep, erector spinae
                # columns, gluteus maximus/medius, hamstrings, and medial/lateral gastrocnemius.
                f"M{ax + s * 2:.1f} {y['eye'] + 14:.1f}"
                f"L{ax + s * (s_w - 18):.1f} {y['shoulder'] + 4:.1f}"
                f"L{ax + s * 2:.1f} {y['xiphoid'] + 4:.1f}Z"
                f"M{ax + s * (c_w + 1):.1f} {y['axilla'] + 6:.1f}"
                f"Q{ax + s * (w_w + 4):.1f} {y['waist'] - 6:.1f} "
                f"{ax + s * 6:.1f} {y['iliac'] - 4:.1f}"
                f"M{ax + s * 6:.1f} {y['axilla'] + 16:.1f}"
                f"L{ax + s * 16:.1f} {y['axilla'] + 18:.1f}"
                f"L{ax + s * 15:.1f} {y['iliac'] - 2:.1f}"
                f"L{ax + s * 6:.1f} {y['iliac'] - 2:.1f}Z"
                f"M{ax + s * 4:.1f} {y['iliac'] + 4:.1f}"
                f"Q{ax + s * (h_w - 4):.1f} {y['hip'] - 6:.1f} "
                f"{ax + s * (h_w - 6):.1f} {y['crotch'] + 16:.1f}"
                f"Q{ax + s * 26:.1f} {y['crotch'] + 28:.1f} "
                f"{ax + s * 4:.1f} {y['crotch'] + 16:.1f}Z"
                f"M{ax + s * (16 * lw):.1f} {y['crotch'] + 26:.1f}"
                f"Q{ax + s * (36 * lw):.1f} {y['knee'] - 56:.1f} "
                f"{ax + s * (28 * lw):.1f} {y['knee'] - 4:.1f}"
                f"M{ax + s * (18 * lw):.1f} {y['knee'] + 12:.1f}"
                f"Q{ax + s * (42 * lw):.1f} {y['calf'] - 2:.1f} "
                f"{ax + s * (24 * lw):.1f} {y['calf'] + 34:.1f}"
                f"Q{ax + s * (14 * lw):.1f} {y['calf'] + 4:.1f} "
                f"{ax + s * (18 * lw):.1f} {y['knee'] + 12:.1f}Z"
            )
        )
    )
    fibers_back = _tidy(
        _mirror(
            lambda s: (
                f"M{ax + s * 5:.1f} {y['shoulder'] + 6:.1f}"
                f"L{ax + s * (s_w - 28):.1f} {y['shoulder'] + 6:.1f}"
                f"M{ax + s * 6:.1f} {y['axilla'] + 18:.1f}"
                f"L{ax + s * (c_w - 8):.1f} {y['axilla'] + 10:.1f}"
                f"M{ax + s * 11:.1f} {y['axilla'] + 24:.1f}V{y['iliac'] - 8:.1f}"
                f"M{ax + s * (23 * lw):.1f} {y['calf'] + 34:.1f}V{y['ankle'] - 2:.1f}"
            )
        )
    )
    return (
        {"bellies": bellies_front, "fibers": fibers_front, "artefact_zones": artefact_front},
        {"bellies": bellies_back, "fibers": fibers_back},
    )


def _build_skeletal(
    params: FigureWidthParams,
    arm: Mapping[str, tuple[float, float]],
) -> tuple[dict[str, object], dict[str, object]]:
    """Build anterior and posterior cranial, axial, ribcage, pelvic, and limb skeletal paths."""

    s_w = params.shoulder
    c_w = params.chest
    h_w = params.hip
    lw = params.leg
    y = LANDMARK_Y
    ax = AXIS_X
    joint = arm["J"]
    elbow = arm["E"]
    wrist = arm["W"]
    knuckle = arm["K"]

    axial_front = _tidy(
        # Cranial vault, orbital rims, mandible, clavicles, manubrium, sternum, xiphoid, pelvis.
        f"M{ax - 25:.1f} {y['eye'] - 2:.1f}"
        f"A25 32 0 1 1 {ax + 25:.1f} {y['eye'] - 2:.1f}"
        f"Q{ax + 22:.1f} {y['chin'] - 4:.1f} {ax:.1f} {y['chin'] - 2:.1f}"
        f"Q{ax - 22:.1f} {y['chin'] - 4:.1f} {ax - 25:.1f} {y['eye'] - 2:.1f}"
        + _mirror(
            lambda s: (
                f"M{ax + s * 13 - 6:.1f} {y['eye']:.1f}a6 4 0 1 0 12 0a6 4 0 1 0-12 0"
                f"M{ax + s * 8:.1f} {y['shoulder'] - 2:.1f}"
                f"Q{ax + s * (s_w * 0.48):.1f} {y['shoulder'] - 8:.1f} "
                f"{ax + s * (joint[0] - 2):.1f} {y['shoulder'] + 2:.1f}"
                f"M{ax + s * 6:.1f} {y['iliac'] + 12:.1f}"
                f"Q{ax + s * (h_w - 14):.1f} {y['iliac'] - 4:.1f} "
                f"{ax + s * (h_w - 12):.1f} {y['hip'] - 6:.1f}"
                f"Q{ax + s * 28:.1f} {y['crotch'] - 4:.1f} "
                f"{ax + s * 4:.1f} {y['crotch'] - 8:.1f}Z"
            )
        )
        + f"M{ax - 7:.1f} {y['shoulder'] + 2:.1f}h14l-3 18l-2 52l-2 10l-2-10l-2-52z"
    )

    def _rib_pair(start_dx: float, base_dy: float, idx: int) -> str:
        return "".join(
            f"M{ax + s * start_dx:.1f} {y['shoulder'] + base_dy + idx * 12:.1f}"
            f"Q{ax + s * (c_w - 12 + min(idx, 4) * 1.5):.1f} "
            f"{y['shoulder'] + base_dy - 2 + idx * 12:.1f} "
            f"{ax + s * (c_w - 8 - max(0, idx - 5) * 4):.1f} "
            f"{y['shoulder'] + base_dy + 8 + idx * 12:.1f}"
            for s in (1, -1)
        )

    ribs_front = _tidy("".join(_rib_pair(6.0, 16.0, idx) for idx in range(7)))
    appendicular_front = _tidy(
        _mirror(
            lambda s: (
                # Humerus, radius + ulna, femur, patella, tibia + fibula.
                f"M{ax + s * joint[0]:.1f} {joint[1] + 4:.1f}"
                f"L{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"M{ax + s * (elbow[0] + 2):.1f} {elbow[1] + 2:.1f}"
                f"L{ax + s * (wrist[0] + 2):.1f} {wrist[1]:.1f}"
                f"M{ax + s * (elbow[0] - 2):.1f} {elbow[1] + 2:.1f}"
                f"L{ax + s * (wrist[0] - 3):.1f} {wrist[1]:.1f}"
                f"L{ax + s * knuckle[0]:.1f} {knuckle[1]:.1f}"
                f"M{ax + s * (h_w - 22):.1f} {y['hip'] - 2:.1f}"
                f"L{ax + s * (26 * lw):.1f} {y['knee'] - 6:.1f}"
                f"M{ax + s * (26 * lw) - 5:.1f} {y['knee'] - 2:.1f}a5 6 0 1 0 10 0a5 6 0 1 0-10 0"
                f"M{ax + s * (25 * lw):.1f} {y['knee'] + 6:.1f}"
                f"L{ax + s * (21 * lw):.1f} {y['ankle']:.1f}"
                f"M{ax + s * (30 * lw):.1f} {y['knee'] + 10:.1f}"
                f"L{ax + s * (26 * lw):.1f} {y['ankle'] - 2:.1f}"
            )
        )
    )
    landmarks_front: list[list[object]] = [
        [round(ax, 1), round(y["vertex"] + 2, 1), "Vertex (Cz reference)"],
        [round(ax, 1), round(y["eye"] - 3, 1), "Nasion (10–20 anterior fiducial)"],
        [round(ax, 1), round(y["xiphoid"], 1), "Xiphoid process (chest-strap reference)"],
        [round(ax + h_w - 14, 1), round(y["iliac"] + 4, 1), "Anterior superior iliac spine (ASIS)"],
        [round(ax - wrist[0] + 3, 1), round(wrist[1] - 4, 1), "Ulnar styloid (wrist PPG spacing)"],
    ]

    axial_back = _tidy(
        # Occiput, vertebral column C1-L5 with spinous ticks, sacrum, scapulae, and iliac crests.
        f"M{ax - 25:.1f} {y['eye'] + 2:.1f}"
        f"A25 32 0 1 1 {ax + 25:.1f} {y['eye'] + 2:.1f}"
        f"Q{ax:.1f} {y['nose'] + 12:.1f} {ax - 25:.1f} {y['eye'] + 2:.1f}"
        f"M{ax:.1f} {y['nose'] + 10:.1f}V{y['crotch'] - 10:.1f}"
        + "".join(
            f"M{ax - 4.5:.1f} {yy:.1f}h9" for yy in range(int(y["neck"]), int(y["iliac"] + 4), 12)
        )
        + (f"M{ax - 12:.1f} {y['iliac'] + 2:.1f}h24l-12 28z")
        + _mirror(
            lambda s: (
                f"M{ax + s * 16:.1f} {y['shoulder'] + 8:.1f}"
                f"L{ax + s * (s_w - 28):.1f} {y['shoulder'] + 4:.1f}"
                f"L{ax + s * (s_w - 34):.1f} {y['axilla'] + 26:.1f}Z"
                f"M{ax + s * 10:.1f} {y['iliac'] + 6:.1f}"
                f"Q{ax + s * (h_w - 10):.1f} {y['iliac'] - 4:.1f} "
                f"{ax + s * (h_w - 10):.1f} {y['hip'] + 2:.1f}"
            )
        )
    )
    ribs_back = _tidy("".join(_rib_pair(5.0, 18.0, idx) for idx in range(7)))
    appendicular_back = _tidy(
        _mirror(
            lambda s: (
                f"M{ax + s * joint[0]:.1f} {joint[1] + 4:.1f}"
                f"L{ax + s * elbow[0]:.1f} {elbow[1]:.1f}"
                f"L{ax + s * wrist[0]:.1f} {wrist[1]:.1f}"
                f"M{ax + s * (h_w - 20):.1f} {y['hip']:.1f}"
                f"L{ax + s * (25 * lw):.1f} {y['knee']:.1f}"
                f"L{ax + s * (22 * lw):.1f} {y['ankle']:.1f}"
                f"M{ax + s * (22 * lw) - 4:.1f} {SOLE_Y - 10:.1f}a4 5 0 1 0 8 0a4 5 0 1 0-8 0"
            )
        )
    )
    c7_ring = [round(ax, 1), round(y["shoulder"] - 6.0, 1)]
    return (
        {
            "axial": axial_front,
            "ribs": ribs_front,
            "appendicular": appendicular_front,
            "landmarks": landmarks_front,
        },
        {
            "axial": axial_back,
            "ribs": ribs_back,
            "appendicular": appendicular_back,
            "c7_ring": c7_ring,
        },
    )


def _build_variant_geometry(variant_id: FigureVariantId) -> dict[str, object]:
    """Assemble anterior and posterior 5-system vector geometry for one body figure variant."""

    params = FIGURE_WIDTH_PARAMS[variant_id]
    _, arm = _arm_contour(params, dorsal=False)
    cut_front, cut_back = _build_cutaneous(params, arm)
    nerv_front, nerv_back = _build_nervous(params, arm)
    cv_front, cv_back = _build_cardiovascular(params, arm)
    musc_front, musc_back = _build_muscular(params, arm)
    skel_front, skel_back = _build_skeletal(params, arm)
    return {
        "front": {
            "cutaneous": cut_front,
            "nervous": nerv_front,
            "cardiovascular": cv_front,
            "muscular": musc_front,
            "skeletal": skel_front,
        },
        "back": {
            "cutaneous": cut_back,
            "nervous": nerv_back,
            "cardiovascular": cv_back,
            "muscular": musc_back,
            "skeletal": skel_back,
        },
    }


def build_layers_payload() -> dict[str, object]:
    """Build the complete ``fluctara.sensory-layers.v1`` payload for ``sensory-data.js``."""

    payload: dict[str, object] = {
        "schema": LAYERS_SCHEMA_VERSION,
        "default_mode": DEFAULT_LAYER_MODE,
        "disclaimer": LAYERS_DISCLAIMER,
        "dynamics": {
            "default_breath_bpm": DEFAULT_BREATH_BPM,
            "default_pulse_bpm": DEFAULT_PULSE_BPM,
            "max_pulse_opacity": MAX_PULSE_OPACITY,
            "max_diaphragm_excursion": MAX_DIAPHRAGM_EXCURSION,
        },
        "systems": [spec.to_dict() for spec in ANATOMICAL_LAYERS],
        "modes": [mode.to_dict() for mode in LAYER_MODES],
        "variants": {vid: _build_variant_geometry(vid) for vid in _VARIANT_IDS},
    }
    validate_layers_payload(payload)
    return payload


def _validate_pulse_tracks(variant_id: str, raw_tracks: object) -> None:
    if not isinstance(raw_tracks, Sequence) or isinstance(raw_tracks, str) or len(raw_tracks) < 2:
        raise ValueError(f"layers variant {variant_id!r} requires at least 2 arterial pulse tracks")
    for track in raw_tracks:
        if not isinstance(track, Sequence) or isinstance(track, str) or len(track) < 3:
            raise ValueError(f"layers variant {variant_id!r} pulse track must contain >=3 points")
        for pt in track:
            if (
                not isinstance(pt, Sequence)
                or isinstance(pt, str)
                or len(pt) != 2
                or not isinstance(pt[0], (int, float))
                or not isinstance(pt[1], (int, float))
                or not (0.0 <= float(pt[0]) <= 460.0)
                or not (40.0 <= float(pt[1]) <= 740.0)
            ):
                raise ValueError(
                    f"layers variant {variant_id!r} pulse track point out of figure bounds: {pt!r}"
                )


def _validate_variant_views(variant_id: str, raw_variant: object) -> None:
    if not isinstance(raw_variant, Mapping):
        raise ValueError(f"layers variant {variant_id!r} must be a mapping")
    for view in ("front", "back"):
        view_map = raw_variant.get(view)
        if not isinstance(view_map, Mapping):
            raise ValueError(f"layers variant {variant_id!r} missing {view!r} geometry")
        for sys_id in LAYER_SYSTEM_ORDER:
            bucket = view_map.get(sys_id)
            if not isinstance(bucket, Mapping) or not bucket:
                raise ValueError(f"layers variant {variant_id!r}/{view} missing system {sys_id!r}")
            for key, val in bucket.items():
                if isinstance(val, str) and not val.strip():
                    raise ValueError(
                        f"layers variant {variant_id!r}/{view}/{sys_id}.{key} is empty"
                    )
        if view == "front":
            cv_front = view_map["cardiovascular"]
            assert isinstance(cv_front, Mapping)
            _validate_pulse_tracks(variant_id, cv_front.get("pulse_tracks"))


def validate_layers_payload(payload: Mapping[str, object]) -> None:
    """Refuse malformed schemas, uncited systems, unsafe brightness, or missing variant paths."""

    if payload.get("schema") != LAYERS_SCHEMA_VERSION:
        raise ValueError(f"layers.schema must equal {LAYERS_SCHEMA_VERSION!r}")
    if payload.get("default_mode") != DEFAULT_LAYER_MODE:
        raise ValueError(f"layers.default_mode must equal {DEFAULT_LAYER_MODE!r}")
    disclaimer = str(payload.get("disclaimer", "")).lower()
    if "not a medical device" not in disclaimer:
        raise ValueError("layers.disclaimer must state the non-medical limit explicitly")

    dynamics = payload.get("dynamics")
    if not isinstance(dynamics, Mapping):
        raise ValueError("layers.dynamics must be a mapping")
    max_op = dynamics.get("max_pulse_opacity")
    if not isinstance(max_op, (int, float)) or float(max_op) > MAXIMUM_VISUAL_BRIGHTNESS:
        raise ValueError("layers.dynamics.max_pulse_opacity exceeds MAXIMUM_VISUAL_BRIGHTNESS")

    systems = payload.get("systems")
    if not isinstance(systems, Sequence) or isinstance(systems, str):
        raise ValueError("layers.systems must be a sequence")
    seen_systems: list[str] = []
    for item in systems:
        if not isinstance(item, Mapping):
            raise ValueError("every layers.systems entry must be a mapping")
        if not str(item.get("citation", "")).strip():
            raise ValueError(f"layer system {item.get('id')!r} requires a primary citation")
        seen_systems.append(str(item.get("id", "")))
    if tuple(seen_systems) != LAYER_SYSTEM_ORDER:
        raise ValueError(f"layers.systems must match {LAYER_SYSTEM_ORDER}, got {seen_systems}")

    modes = payload.get("modes")
    if not isinstance(modes, Sequence) or isinstance(modes, str):
        raise ValueError("layers.modes must be a sequence")
    seen_modes: list[str] = []
    for mode in modes:
        if not isinstance(mode, Mapping):
            raise ValueError("every layers.modes entry must be a mapping")
        seen_modes.append(str(mode.get("id", "")))
    if tuple(seen_modes) != LAYER_MODE_ORDER:
        raise ValueError(f"layers.modes must match {LAYER_MODE_ORDER}, got {seen_modes}")

    variants = payload.get("variants")
    if not isinstance(variants, Mapping):
        raise ValueError("layers.variants must be a mapping")
    if set(variants.keys()) != set(_VARIANT_IDS):
        raise ValueError(f"layers.variants must contain {_VARIANT_IDS}, got {sorted(variants)}")
    for vid in _VARIANT_IDS:
        _validate_variant_views(vid, variants[vid])
