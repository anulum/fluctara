# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical anatomy variants, cited placement/physiology notes, and EEG 10-20 overlays
"""Build and validate the Addendum 4B clinical anatomy and EEG 10–20 payload for ``/sensory/``.

This module keeps clinical figure variants (neutral, female, male), optional
frame proportions, primary-source cited placement and physiology notes (notes
only — zero cycle tracking or medical claims), and manufacturer-cited per-device
EEG 10–20 montages cleanly separated from ``tools/public_sensory_site.py``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from typing import Final, Literal

from fluctara.devices.catalog import DeviceInfo, DeviceType
from tools.public_sensory_content import INTERFACE_SPECS, BodyView, MarkerPlacement
from tools.public_sensory_figure import (
    FigureVariantId,
    GeneratedFigure,
    TactileRect,
    generate_all_figures,
)

ProportionId = Literal["standard", "compact", "broad"]

_SITE_VIEWS: Final[Mapping[str, tuple[BodyView, ...]]] = {
    spec.id: spec.views for spec in INTERFACE_SPECS
}

#: Deterministically generated 8-head clinical figures (neutral, female, male).
GENERATED_FIGURES: Final[Mapping[FigureVariantId, GeneratedFigure]] = generate_all_figures(
    _SITE_VIEWS
)

#: Lean integer neutral silhouette for the inline static no-JS HTML fallback (~3.15 kB).
NEUTRAL_SILHOUETTE_COMPACT: Final[str] = GENERATED_FIGURES["neutral"].silhouette_compact

#: Per-figure MarkerPlacement map across all 20 sites and active anterior/posterior views.
MARKER_OVERRIDES_BY_FIGURE: Final[
    Mapping[str, Mapping[FigureVariantId, Mapping[BodyView, MarkerPlacement]]]
] = {
    spec.id: {
        vid: {view: GENERATED_FIGURES[vid].placements[view][spec.id] for view in spec.views}
        for vid in ("neutral", "female", "male")
    }
    for spec in INTERFACE_SPECS
}

#: Browser localStorage key for visitor-chosen figure & frame preference only.
FIGURE_STORAGE_KEY: Final[str] = "fluctara-sensory-figure"

#: Explicit GDPR Article 9 boundary statement for menstrual-cycle or reproductive data.
GDPR_SPECIAL_CATEGORY_NOTE: Final[str] = (
    "Notes only — no cycle tracking, no diagnosis, no medical claims. Fluctara does "
    "not collect, infer, or store menstrual-cycle or reproductive data. Any future "
    "in-app feature processing cycle data would constitute GDPR Article 9 special-"
    "category health data and is explicitly deferred for Owner and PM review."
)


@dataclass(frozen=True)
class FigureVariantSpec:
    """Clinical body figure variant with consistent stroke style and text alternative."""

    id: FigureVariantId
    label: str
    short_label: str
    strap_label: str
    strap_y: int
    strap_path: str
    silhouette_path: str
    silhouette_back_path: str
    relief_front: str
    relief_back: str
    front_landmarks: str
    back_landmarks: str
    spine_back: str
    internal_front: str
    internal_back: str
    tactile_zones_front: tuple[TactileRect, ...]
    tactile_zones_back: tuple[TactileRect, ...]
    text_alternative: str

    def to_dict(self) -> dict[str, object]:
        """Serialise one figure variant into the ``fluctara.body-map.v1`` snapshot."""

        return {
            "id": self.id,
            "label": self.label,
            "short_label": self.short_label,
            "strap_label": self.strap_label,
            "strap_y": self.strap_y,
            "strap_path": self.strap_path,
            "silhouette_path": self.silhouette_path,
            "silhouette_back_path": self.silhouette_back_path,
            "relief_front": self.relief_front,
            "relief_back": self.relief_back,
            "front_landmarks": self.front_landmarks,
            "back_landmarks": self.back_landmarks,
            "spine_back": self.spine_back,
            "internal_front": self.internal_front,
            "internal_back": self.internal_back,
            "tactile_zones": {
                "front": [list(rect) for rect in self.tactile_zones_front],
                "back": [list(rect) for rect in self.tactile_zones_back],
            },
            "text_alternative": self.text_alternative,
        }


def _make_variant_spec(
    variant_id: FigureVariantId,
    label: str,
    short_label: str,
    strap_label: str,
    text_alternative: str,
) -> FigureVariantSpec:
    gen = GENERATED_FIGURES[variant_id]
    return FigureVariantSpec(
        id=variant_id,
        label=label,
        short_label=short_label,
        strap_label=strap_label,
        strap_y=gen.strap_y,
        strap_path=gen.strap_path,
        silhouette_path=gen.silhouette_front,
        silhouette_back_path=gen.silhouette_back,
        relief_front=gen.relief_front,
        relief_back=gen.relief_back,
        front_landmarks=gen.details_front,
        back_landmarks=gen.details_back,
        spine_back=gen.spine_back,
        internal_front=gen.internal_front,
        internal_back=gen.internal_back,
        tactile_zones_front=gen.tactile_zones_front,
        tactile_zones_back=gen.tactile_zones_back,
        text_alternative=text_alternative,
    )


FIGURE_VARIANTS: Final[tuple[FigureVariantSpec, ...]] = (
    _make_variant_spec(
        variant_id="neutral",
        label="Neutral (default)",
        short_label="Neutral",
        strap_label="Chest-strap ECG line (lower sternum / xiphoid)",
        text_alternative=(
            "Clinical neutral 8-head anatomical figure showing sensor landmarks at the 10–20 "
            "scalp grid, ears and mastoids, clavicles, sternum, costal margins, lower-sternum "
            "chest-strap line, dorsal spine and scapulae, wrists, and anatomical hands."
        ),
    ),
    _make_variant_spec(
        variant_id="female",
        label="Female",
        short_label="Female",
        strap_label="Inframammary chest-strap line (under bust / underband)",
        text_alternative=(
            "Clinical female 8-head anatomical figure rendered in the same non-sexualised stroke "
            "style, marking the inframammary chest-strap line seated below breast tissue and "
            "underneath a sports-bra underband, together with 10–20 scalp, ear and mastoid, "
            "clavicle, sternum, dorsal spine, wrist, and palmar hand landmarks."
        ),
    ),
    _make_variant_spec(
        variant_id="male",
        label="Male",
        short_label="Male",
        strap_label="Lower-sternum chest-strap line (below pectorals)",
        text_alternative=(
            "Clinical male 8-head anatomical figure rendered in the same non-sexualised stroke "
            "style, marking the lower-sternum precordial chest-strap line beneath the pectoral "
            "margin, together with 10–20 scalp, ear and mastoid, clavicle, sternum, dorsal "
            "spine, wrist, and palmar hand landmarks."
        ),
    ),
)


@dataclass(frozen=True)
class ProportionSpec:
    """Visitor-chosen horizontal clinical frame proportion (non-stigmatising)."""

    id: ProportionId
    label: str
    scale_x: float
    description: str

    def to_dict(self) -> dict[str, object]:
        """Serialise one proportion option."""

        return {
            "id": self.id,
            "label": self.label,
            "scale_x": self.scale_x,
            "description": self.description,
        }


PROPORTION_MODES: Final[tuple[ProportionSpec, ...]] = (
    ProportionSpec("standard", "Standard", 1.0, "Standard clinical reference frame (1.0×)."),
    ProportionSpec("compact", "Compact", 0.92, "Narrower thoracic and wrist frame (0.92×)."),
    ProportionSpec("broad", "Broad", 1.08, "Broader shoulder and thoracic frame (1.08×)."),
)


@dataclass(frozen=True)
class PlacementNoteSpec:
    """Primary-source cited sensor placement note per anatomical figure variant."""

    id: str
    site_id: str
    variants: tuple[FigureVariantId, ...]
    title: str
    summary: str
    citation: str

    def to_dict(self) -> dict[str, object]:
        """Serialise one placement note."""

        return {
            "id": self.id,
            "site_id": self.site_id,
            "variants": list(self.variants),
            "title": self.title,
            "summary": self.summary,
            "citation": self.citation,
        }


PLACEMENT_NOTES: Final[tuple[PlacementNoteSpec, ...]] = (
    PlacementNoteSpec(
        id="ecg-inframammary",
        site_id="chest-ecg",
        variants=("female", "neutral"),
        title="Chest strap & precordial ECG — inframammary / underband fit",
        summary=(
            "Breast tissue attenuates precordial ECG amplitudes and can lift electrodes off "
            "the skin. Seat chest-strap sensors (such as Polar H10) flush on bare skin in or "
            "immediately below the inframammary fold, tucked underneath — never over — a "
            "sports-bra underband, with moistened electrode pads."
        ),
        citation=(
            "Kligfield et al. (2007), AHA/ACCF/HRS ECG Standardization Statement, Circulation "
            "115(10):1306–1324, DOI 10.1161/CIRCULATIONAHA.106.180200; Polar H10 User Manual."
        ),
    ),
    PlacementNoteSpec(
        id="ecg-lower-sternum",
        site_id="chest-ecg",
        variants=("neutral", "male"),
        title="Chest strap & precordial ECG — lower-sternum / xiphoid fit",
        summary=(
            "Position the transmitter just below the lower pectoral margin over the xiphoid "
            "process with moistened lateral electrode strips flush against the lower ribcage "
            "to reduce pectoral EMG artefact and keep R-peak polarity clean."
        ),
        citation=(
            "Kligfield et al. (2007), Circulation 115(10):1306–1324, "
            "DOI 10.1161/CIRCULATIONAHA.106.180200; Polar H10 User Manual."
        ),
    ),
    PlacementNoteSpec(
        id="respiration-belt-fit",
        site_id="chest-breath",
        variants=("neutral", "female", "male"),
        title="Respiration belt — costal margin & diaphragm excursion",
        summary=(
            "Place a single-channel expansion belt over the lower costal margin / epigastrium. "
            "Thoracic-to-abdominal breathing ratios differ across individuals and postures, so "
            "keep tension snug enough to register quiet breaths without restricting inhalation."
        ),
        citation=(
            "Kaneko & Horie (2012), Breathing movements of the chest and abdominal wall in "
            "healthy subjects, Respir. Care 57(9):1442–1451, DOI 10.4187/respcare.01655."
        ),
    ),
    PlacementNoteSpec(
        id="wrist-finger-ppg-fit",
        site_id="wrist-emotibit",
        variants=("neutral", "female", "male"),
        title="Wrist & finger optical PPG fit across frame sizes",
        summary=(
            "Wear optical wrist sensors one to two finger-widths proximal to the ulnar styloid "
            "with flush, non-occlusive contact. Narrower wrists and cooler distal skin lower "
            "perfusion index and raise motion noise; proper strap sizing or upper-forearm "
            "placement improves signal stability."
        ),
        citation=(
            "Fine et al. (2021), Sources of Inaccuracy in Photoplethysmography for Continuous "
            "Cardiovascular Monitoring, Biosensors 11(4):126, DOI 10.3390/bios11040126."
        ),
    ),
    PlacementNoteSpec(
        id="scalp-ear-mastoid-fit",
        site_id="scalp-eeg",
        variants=("neutral", "female", "male"),
        title="Scalp 10–20, headband, ear & mastoid contact",
        summary=(
            "Forehead headbands (Muse 2 / Muse S) require hair-free skin at AF7/AF8/Fpz and "
            "flush mastoid contact behind the ears (TP9/TP10). Over parietal and occipital "
            "sites (Crown, OpenBCI), part dense or textured hair cleanly under comb or "
            "saline/gel electrodes to keep contact impedance low."
        ),
        citation=(
            "Etienne et al. (2020), Novel Electrodes for Reliable EEG Recordings on Coarse "
            "and Curly Hair, IEEE EMBC 2020:6151–6154, DOI 10.1109/EMBC44109.2020.9176067."
        ),
    ),
)


@dataclass(frozen=True)
class PhysiologyNoteSpec:
    """Primary-source cited sex-specific or cycle-related measurement note (notes only)."""

    id: str
    topic: str
    summary: str
    citation: str

    def to_dict(self) -> dict[str, str]:
        """Serialise one measurement physiology note."""

        return {
            "id": self.id,
            "topic": self.topic,
            "summary": self.summary,
            "citation": self.citation,
        }


PHYSIOLOGY_NOTES: Final[tuple[PhysiologyNoteSpec, ...]] = (
    PhysiologyNoteSpec(
        id="hrv-sex-baseline",
        topic="Resting HRV & heart-rate baselines",
        summary=(
            "Across 172 studies (63,612 healthy adults), females showed slightly shorter mean "
            "R-R intervals (higher resting heart rate) alongside higher high-frequency vagal "
            "HRV power (HF-HRV) and lower LF/HF ratio on average. Interpret session metrics "
            "against each individual's own baseline rather than a pooled population norm."
        ),
        citation=(
            "Koenig & Thayer (2016), Sex differences in healthy human heart rate variability: "
            "A meta-analysis, Neurosci. Biobehav. Rev. 64:288–310, "
            "DOI 10.1016/j.neubiorev.2016.03.007."
        ),
    ),
    PhysiologyNoteSpec(
        id="hrv-cycle-variation",
        topic="Menstrual-cycle HRV variation (note only)",
        summary=(
            "Systematic reviews and within-person studies report lower vagally mediated HRV "
            "(RMSSD, HF-HRV) in the mid-to-late luteal phase than in follicular and ovulatory "
            "phases, co-varying with progesterone. Multi-week baseline changes may reflect "
            "normal cyclical physiology rather than sensor fault or session drift."
        ),
        citation=(
            "Schmalenberger et al. (2019), J. Clin. Med. 8(11):1946, DOI 10.3390/jcm8111946; "
            "Schmalenberger et al. (2020), J. Clin. Med. 9(3):617, DOI 10.3390/jcm9030617."
        ),
    ),
    PhysiologyNoteSpec(
        id="skin-temp-variation",
        topic="Skin & distal temperature baseline shifts",
        summary=(
            "Post-ovulatory progesterone raises basal and overnight distal skin temperature by "
            "roughly 0.3–0.5 °C across the luteal phase, while peripheral extremity temperature "
            "tracks ambient cooling more strongly in smaller frames. Treat skin temperature "
            "channels as within-session relative change only."
        ),
        citation=(
            "Baker et al. (2020), Temperature regulation in women: Effects of the menstrual "
            "cycle, Temperature 7(3):226–262, DOI 10.1080/23328940.2020.1735927."
        ),
    ),
    PhysiologyNoteSpec(
        id="respiration-drive",
        topic="Ventilatory drive & respiration baseline",
        summary=(
            "Progesterone modestly elevates resting minute ventilation during the luteal phase, "
            "and comfortable breathing frequency varies with lung volume and posture. Breath-"
            "pacing loops adapt to the user's comfortable rhythm instead of a fixed rate."
        ),
        citation=(
            "Behan & Wenninger (2008), Sex steroidal hormones and respiratory control, "
            "Respir. Physiol. Neurobiol. 164(1–2):213–221, DOI 10.1016/j.resp.2008.06.006."
        ),
    ),
    PhysiologyNoteSpec(
        id="clas-sws-decline-effect",
        topic="Slow-wave acoustic stimulation — decline effect & zero outcome claim",
        summary=(
            "Meta-analyses of closed-loop acoustic stimulation during slow-wave sleep report a "
            "small, non-significant overall episodic-memory effect (Hedges' g = 0.25, p = 0.07; "
            "177 participants), with the authors judging the evidence not sufficient to recommend "
            "commercially available devices, and a steep publication-year decline explaining 91.8% "
            "of heterogeneity (predicted d_δ = 0.99 in 2013 to −0.39 by 2021; test–retest "
            "reliability ρ_d = 0.01). Fluctara's sws_plas mode checks audio route latency (under "
            "40 ms, 12 ms linear de-click ramps, refusing unmeasured routes and Bluetooth A2DP); "
            "this gate is not yet hardware-qualified, and Fluctara makes no claim of memory "
            "consolidation, sleep improvement, or cognitive efficacy."
        ),
        citation=(
            "Wunderlin et al. (2021), Sleep 44(7):zsaa296, DOI 10.1093/sleep/zsaa296; "
            "Harlow et al. (2023), Frontiers in Sleep 2:1082253, "
            "DOI 10.3389/frsle.2023.1082253."
        ),
    ),
)

#: Standard International 10-20 / 10-10 cranial top-down coordinates (280x280 viewBox, c=(140,144)).
EEG_10_20_COORDS: Final[Mapping[str, tuple[int, int]]] = {
    "Fpz": (140, 52),
    "Fp1": (108, 58),
    "Fp2": (172, 58),
    "AF7": (80, 74),
    "AF8": (200, 74),
    "F7": (60, 96),
    "F5": (82, 96),
    "F3": (104, 96),
    "Fz": (140, 94),
    "F4": (176, 96),
    "F6": (198, 96),
    "F8": (220, 96),
    "A1": (25, 158),
    "A2": (255, 158),
    "T7": (46, 144),
    "C3": (96, 144),
    "Cz": (140, 144),
    "C4": (184, 144),
    "T8": (234, 144),
    "CP3": (96, 170),
    "CP4": (184, 170),
    "TP9": (36, 178),
    "TP10": (244, 178),
    "P7": (60, 194),
    "P3": (104, 196),
    "Pz": (140, 198),
    "P4": (176, 196),
    "P8": (220, 194),
    "PO7": (80, 216),
    "PO3": (106, 218),
    "PO4": (174, 218),
    "PO8": (200, 216),
    "O1": (108, 236),
    "Oz": (140, 240),
    "O2": (172, 236),
}


@dataclass(frozen=True)
class EegMontageSpec:
    """Manufacturer-cited EEG 10-20 / 10-10 electrode layout for one catalogued device."""

    device_type: DeviceType
    label: str
    electrodes: tuple[str, ...]
    reference: tuple[str, ...]
    reference_label: str
    configurable: bool
    citation: str
    note: str = ""


_FIXED_EEG_MONTAGES: Final[tuple[EegMontageSpec, ...]] = (
    *(
        EegMontageSpec(
            device_type=device,
            label=label,
            electrodes=("TP9", "AF7", "AF8", "TP10"),
            reference=("Fpz",),
            reference_label="Ref: Fpz (forehead centre)",
            configurable=False,
            citation=(
                "Interaxon Muse 2 technical specifications — fixed 4-channel dry headband "
                "(TP9, AF7, AF8, TP10; Fpz reference; 256 Hz; choosemuse.com)."
            ),
        )
        for device, label in (
            (DeviceType.MUSE_2, "Muse 2 (4 ch)"),
            (DeviceType.MUSE_2_BLED, "Muse 2 via BLED112 (4 ch)"),
        )
    ),
    *(
        EegMontageSpec(
            device_type=device,
            label=label,
            electrodes=("TP9", "AF7", "AF8", "TP10"),
            reference=(),
            reference_label="Reference unspecified",
            configurable=False,
            citation="BrainFlow 5.24.0, brainflow_boards.cpp:737–779 (915009af).",
            note="Local BrainFlow. EEG at 256 Hz and independent motion at 52 Hz.",
        )
        for device, label in (
            (DeviceType.MUSE_2016, "Muse 2016 (4 ch)"),
            (DeviceType.MUSE_2016_BLED, "Muse 2016 via BLED112 (4 ch)"),
        )
    ),
    EegMontageSpec(
        device_type=DeviceType.ENOPHONE,
        label="Enophone (4 ch)",
        electrodes=("A2", "A1", "C4", "C3"),
        reference=(),
        reference_label="Reference unspecified",
        configurable=False,
        citation="BrainFlow 5.24.0, brainflow_boards.cpp:645–655 (915009af).",
        note="Original Enophone. Paired Bluetooth, 250 Hz. Ear positions are illustrative.",
    ),
    *(
        EegMontageSpec(
            device_type=device,
            label=label,
            electrodes=("TP9", "AF7", "AF8", "TP10"),
            reference=("Fpz",),
            reference_label="Ref: Fpz (forehead centre)",
            configurable=False,
            citation=(
                "Interaxon Muse S (Gen 2) technical specifications — fixed 4-channel soft headband "
                "(TP9, AF7, AF8, TP10; Fpz reference; 256 Hz; choosemuse.com)."
            ),
            note=(
                "Muse S (Gen 2) montage. Muse S Athena has not been tested on hardware. "
                "Athena supports local file playback only (board 67)."
            ),
        )
        for device, label in (
            (DeviceType.MUSE_S, "Muse S Gen 2 (4 ch)"),
            (DeviceType.MUSE_S_BLED, "Muse S Gen 2 via BLED112 (4 ch)"),
        )
    ),
    *(
        EegMontageSpec(
            device_type=device,
            label=label,
            electrodes=("T3", "T4", "O1", "O2"),
            reference=("Fpz",),
            reference_label="Reference at Fpz, separate common electrode (GND)",
            configurable=False,
            citation=(
                "BrainBit Developer Zone, Device recommendation "
                "(sdk.brainbit.com/device-recommendation/, "
                "checked 2026-12-24). Channel order from BrainFlow 5.24.0, boards 7 and 18."
            ),
            note=(
                "T3 and T4 are the temporal sites now called T7 and T8. "
                "O1 and O2 sit over the back of the head. " + transport
            ),
        )
        for device, label, transport in (
            (DeviceType.BRAINBIT, "BrainBit (4 ch)", "Local Bluetooth on Windows or macOS."),
            (
                DeviceType.BRAINBIT_BLED,
                "BrainBit BLED112 (4 ch)",
                "Legacy USB dongle with a serial port.",
            ),
        )
    ),
    EegMontageSpec(
        device_type=DeviceType.NEUROSITY_CROWN,
        label="Neurosity Crown (8 ch)",
        electrodes=("CP3", "C3", "F5", "PO3", "PO4", "F6", "C4", "CP4"),
        reference=("T7", "T8"),
        reference_label="Ref / Bias: T7, T8 (temporal)",
        configurable=False,
        citation=(
            "Neurosity Crown documentation — fixed 8-channel sensor array "
            "(CP3, C3, F5, PO3, PO4, F6, C4, CP4; T7/T8 reference/bias; 256 Hz; neurosity.co)."
        ),
    ),
    EegMontageSpec(
        device_type=DeviceType.UNICORN_HYBRID_BLACK,
        label="g.tec Unicorn Hybrid Black (8 ch)",
        electrodes=("Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8"),
        reference=(),
        reference_label="Ref / Ground: left and right mastoids (adhesive electrodes)",
        configurable=False,
        citation=(
            "BrainFlow 5.24.0 Unicorn board descriptor (Fz, C3, Cz, C4, Pz, PO7, Oz, PO8; "
            "250 Hz); g.tec Unicorn Suite Hybrid Black user manual (mastoid reference and "
            "ground; github.com/unicorn-bi)."
        ),
    ),
)

_OPENBCI_MONTAGE_META: Final[tuple[tuple[DeviceType, str, str], ...]] = (
    (
        DeviceType.OPENBCI_CYTON,
        "OpenBCI Cyton (8 ch)",
        (
            "OpenBCI Cyton & Ultracortex Mark IV documentation — configurable 10–20 headset; "
            "default 8-channel montage derived from fluctara.devices.catalog (docs.openbci.com)."
        ),
    ),
    (
        DeviceType.OPENBCI_CYTON_DAISY,
        "OpenBCI Cyton+Daisy (16 ch)",
        (
            "OpenBCI Cyton+Daisy & Ultracortex Mark IV documentation — configurable 10–20 "
            "headset; default 16-channel montage derived from fluctara.devices.catalog "
            "(docs.openbci.com)."
        ),
    ),
    (
        DeviceType.OPENBCI_GANGLION_NATIVE,
        "OpenBCI Ganglion (native BLE, 4 ch)",
        "OpenBCI Ganglion documentation (docs.openbci.com). Electrode placement is configurable.",
    ),
    (
        DeviceType.OPENBCI_GANGLION,
        "OpenBCI Ganglion (4 ch)",
        (
            "OpenBCI Ganglion documentation — configurable 4-channel 10–20 board; default "
            "montage derived from fluctara.devices.catalog (docs.openbci.com)."
        ),
    ),
)


def build_eeg_montages(catalog: Mapping[DeviceType, DeviceInfo]) -> list[dict[str, object]]:
    """Build manufacturer-cited EEG 10–20 montages synced with ``DEVICE_CATALOG``."""

    montages: list[dict[str, object]] = []
    for spec in _FIXED_EEG_MONTAGES:
        info = catalog[spec.device_type]
        montages.append(
            {
                "device_type": spec.device_type.value,
                "label": spec.label,
                "display_name": info.display_name,
                "sample_rate": info.sample_rate,
                "channel_count": len(spec.electrodes),
                "electrodes": list(spec.electrodes),
                "reference": list(spec.reference),
                "reference_label": spec.reference_label,
                "configurable": spec.configurable,
                "citation": spec.citation,
                "note": spec.note,
            }
        )
    for dt, label, citation in _OPENBCI_MONTAGE_META:
        info = catalog[dt]
        montages.append(
            {
                "device_type": dt.value,
                "label": label,
                "display_name": info.display_name,
                "sample_rate": info.sample_rate,
                "channel_count": len(info.channel_map),
                "electrodes": list(info.channel_map),
                "reference": [],
                "reference_label": (
                    "Reference and ground follow the Ganglion wiring."
                    if dt in (DeviceType.OPENBCI_GANGLION, DeviceType.OPENBCI_GANGLION_NATIVE)
                    else "Ref / Bias: A1 / A2 ear-clip or mastoid electrodes (SRB2/BIAS)"
                ),
                "configurable": True,
                "citation": citation,
                "note": (
                    "Configurable 10–20 placement; electrodes shown reflect the Fluctara "
                    "default channel_map in fluctara.devices.catalog."
                ),
            }
        )
    return montages


def build_anatomy_payload(catalog: Mapping[DeviceType, DeviceInfo]) -> dict[str, object]:
    """Assemble the complete Addendum 4B clinical anatomy and EEG 10–20 payload."""

    return {
        "storage_key": FIGURE_STORAGE_KEY,
        "default_figure": "neutral",
        "default_proportion": "standard",
        "gdpr_note": GDPR_SPECIAL_CATEGORY_NOTE,
        "figures": [variant.to_dict() for variant in FIGURE_VARIANTS],
        "proportions": [prop.to_dict() for prop in PROPORTION_MODES],
        "placement_notes": [note.to_dict() for note in PLACEMENT_NOTES],
        "physiology_notes": [note.to_dict() for note in PHYSIOLOGY_NOTES],
        "eeg_10_20_coords": {k: {"x": xy[0], "y": xy[1]} for k, xy in EEG_10_20_COORDS.items()},
        "eeg_montages": build_eeg_montages(catalog),
    }


def validate_anatomy_payload(
    anatomy: Mapping[str, object],
    catalog: Mapping[DeviceType, DeviceInfo],
) -> None:
    """Refuse missing body variants, uncited notes, GDPR drift, or EEG montage drift."""

    figures = anatomy.get("figures")
    if not isinstance(figures, Sequence) or isinstance(figures, str):
        raise ValueError("anatomy.figures must be a sequence")
    fig_ids: set[str] = set()
    for fig in figures:
        if not isinstance(fig, Mapping):
            raise ValueError("every anatomy.figures entry must be a mapping")
        fid = str(fig.get("id", ""))
        sil_front = str(fig.get("silhouette_path", "")).strip()
        sil_back = str(fig.get("silhouette_back_path", "")).strip()
        if not sil_front:
            raise ValueError(f"anatomy figure {fid!r} missing silhouette_path")
        if not sil_back or sil_back == sil_front:
            raise ValueError(f"anatomy figure {fid!r} requires a distinct silhouette_back_path")
        if (
            not str(fig.get("relief_front", "")).strip()
            or not str(fig.get("relief_back", "")).strip()
        ):
            raise ValueError(f"anatomy figure {fid!r} missing relief_front or relief_back")
        if not str(fig.get("text_alternative", "")).strip():
            raise ValueError(f"anatomy figure {fid!r} missing text_alternative")
        fig_ids.add(fid)
    if fig_ids != {"neutral", "female", "male"}:
        raise ValueError(f"anatomy.figures must provide neutral/female/male, got {sorted(fig_ids)}")

    gdpr_note = str(anatomy.get("gdpr_note", ""))
    if (
        "GDPR" not in gdpr_note
        or "Article 9" not in gdpr_note
        or "no cycle tracking" not in (gdpr_note.lower())
    ):
        raise ValueError("anatomy.gdpr_note must state the GDPR Article 9 no-cycle-tracking limit")

    for section in ("placement_notes", "physiology_notes"):
        notes = anatomy.get(section)
        if not isinstance(notes, Sequence) or isinstance(notes, str) or not notes:
            raise ValueError(f"anatomy.{section} must be a non-empty sequence")
        for note in notes:
            if not isinstance(note, Mapping) or not str(note.get("citation", "")).strip():
                raise ValueError(f"every anatomy.{section} entry requires a primary citation")

    montages = anatomy.get("eeg_montages")
    if not isinstance(montages, Sequence) or isinstance(montages, str) or not montages:
        raise ValueError("anatomy.eeg_montages must be a non-empty sequence")
    seen_dt: set[str] = set()
    for item in montages:
        if not isinstance(item, Mapping):
            raise ValueError("every anatomy.eeg_montages entry must be a mapping")
        dt_str = str(item.get("device_type", ""))
        dt = DeviceType(dt_str)
        if dt not in catalog:
            raise ValueError(f"EEG montage references unknown catalogue device {dt_str!r}")
        electrodes = item.get("electrodes")
        if not isinstance(electrodes, Sequence) or isinstance(electrodes, str) or not electrodes:
            raise ValueError(f"EEG montage {dt_str!r} must list electrodes")
        for site in electrodes:
            if str(site) not in EEG_10_20_COORDS and site not in ("T3", "T4"):
                raise ValueError(f"EEG montage {dt_str!r} references unknown 10-20 site {site!r}")
        if catalog[dt].channel_map and list(electrodes) != list(catalog[dt].channel_map):
            raise ValueError(f"EEG montage {dt_str!r} drifted from DEVICE_CATALOG channel_map")
        seen_dt.add(dt_str)
    required_montages = {
        "muse_2",
        "muse_s",
        "brainbit",
        "brainbit_bled",
        "neurosity_crown",
        "openbci_cyton",
        "openbci_cyton_daisy",
        "openbci_ganglion",
        "openbci_ganglion_native",
        "unicorn_hybrid_black",
    }
    if not required_montages.issubset(seen_dt):
        raise ValueError(f"missing required EEG montages: {sorted(required_montages - seen_dt)}")


def render_figure_selector_html() -> str:
    """Render the visitor-chosen Neutral/Female/Male and frame proportion selector."""

    fig_btns = "".join(
        f'<button type="button" class="mini-btn fig-btn" data-figure="{v.id}" '
        f'aria-pressed="{"true" if v.id == "neutral" else "false"}">'
        f"{escape(v.short_label, quote=False)}</button>"
        for v in FIGURE_VARIANTS
    )
    prop_btns = "".join(
        f'<button type="button" class="mini-btn prop-btn" data-proportion="{p.id}" '
        f'aria-pressed="{"true" if p.id == "standard" else "false"}">'
        f"{escape(p.label, quote=False)}</button>"
        for p in PROPORTION_MODES
    )
    return (
        '<div class="figure-bar">'
        '<div class="fig-group" role="group" aria-label="Anatomical figure">'
        f'<span class="tool-label">Figure</span>{fig_btns}</div>'
        '<div class="fig-group" role="group" aria-label="Body frame">'
        f'<span class="tool-label">Frame</span>{prop_btns}</div>'
        '<span class="fig-privacy">Visitor-chosen · local only</span>'
        "</div>"
    )


def render_anatomy_reference_html(anatomy: Mapping[str, object]) -> str:
    """Render concise static fallback for EEG 10–20 montages, cited notes, and figure alts."""

    montages = anatomy["eeg_montages"]
    assert isinstance(montages, Sequence)
    montage_btns = "".join(
        f'<button type="button" class="seg-btn eeg-btn" '
        f'data-montage="{escape(str(m["device_type"]), quote=True)}" '
        f'aria-pressed="{"true" if idx == 0 else "false"}">'
        f"{escape(str(m['label']), quote=False)}</button>"
        for idx, m in enumerate(montages)
        if isinstance(m, Mapping)
    )
    static_montages = (
        "<li><b>Muse 2 / S:</b> TP9, AF7, AF8, TP10 (ref Fpz).</li>"
        "<li><b>BrainBit / BLED112:</b> T3, T4, O1, O2 (ref Fpz).</li>"
        "<li><b>Crown:</b> CP3, C3, F5, PO3, PO4, F6, C4, CP4 (ref T7/T8).</li>"
        "<li><b>OpenBCI:</b> configurable 10–20 defaults.</li>"
    )
    variant_alts = "".join(
        f"<li><b>{escape(v.short_label, quote=False)}:</b> "
        f"{escape(v.strap_label, quote=False)}.</li>"
        for v in FIGURE_VARIANTS
    )
    lines = (
        '<section class="guide-band anatomy-ref" id="anatomy-reference" '
        'aria-labelledby="anat-heading"><div class="anat-grid">',
        '<div class="eeg-panel" id="eeg-montage-panel" aria-labelledby="eeg-heading">'
        '<h2 id="eeg-heading">EEG 10–20 Montages</h2>'
        f'<div class="eeg-tabs" id="eeg-tabs" role="group" aria-label="EEG montage">'
        f"{montage_btns}</div>"
        '<div class="eeg-stage">'
        '<svg id="eeg-1020-svg" class="eeg-svg" viewBox="0 0 280 280" role="img" '
        'aria-label="EEG 10–20 top-down scalp montage"></svg>'
        f'<div class="eeg-meta" id="eeg-meta" aria-live="polite">'
        f'<ul class="static-note-list">{static_montages}</ul></div></div></div>',
        '<div class="anat-notes-col"><h2 id="anat-heading">Placement &amp; Physiology Notes</h2>'
        f'<p class="gdpr-flag">{escape(GDPR_SPECIAL_CATEGORY_NOTE, quote=False)}</p>'
        '<h3 class="goal-subhead">Placement by anatomy</h3>'
        '<ul class="cite-list" id="placement-notes-list">'
        "<li><b>ECG, breath, PPG, EEG:</b> Kligfield 2007; Kaneko 2012; "
        "Fine 2021; Etienne 2020.</li></ul>"
        '<h3 class="goal-subhead">Sex-specific &amp; cyclical notes (notes only)</h3>'
        '<ul class="cite-list" id="physiology-notes-list">'
        "<li><b>HRV, temp, breath:</b> Koenig 2016; Schmalenberger 2019/2020; "
        "Baker 2020; Behan 2008.</li></ul>"
        '<details class="device-tech"><summary>Figure text alternatives</summary>'
        f'<ul class="cite-list" id="figure-alts">{variant_alts}</ul></details>'
        "</div></div></section>",
    )
    return "\n".join(lines)
