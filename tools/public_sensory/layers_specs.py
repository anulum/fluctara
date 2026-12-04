# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Physiological system specifications and layer mode definitions
"""Primary-source-cited specifications for the five physiological systems and layer modes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from tools.public_sensory_figure import FigureVariantId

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

VARIANT_IDS: Final[tuple[FigureVariantId, ...]] = ("neutral", "female", "male")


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
