# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Editorial content for the public sensory body map page
"""Own the authored anatomical copy, site placements, loops, and live-preview states.

Keeping editorial content separate from ``tools/public_sensory_site.py`` lets
copy, landmark placements, and device notes evolve and be reviewed independently
of the projection, CSP validation, and rendering machinery.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    SYNCHRONI_RECORDINGS,
    DeviceType,
    IntegrationStatus,
)
from fluctara.visualization.vocabulary import FIGURE_NAMES
from tools.public_sensory_qualification import QualificationRecord as QualificationRecord

PublicStatus = Literal["works_today", "simulated", "planned"]
Direction = Literal["measures", "acts"]
BodyView = Literal["front", "back"]
PriceClass = Literal["low", "mid", "lab", "software", "unknown"]

#: Plain labels for hardware price tiers (EU retail baseline, checked 2026-12-03).
PRICE_CLASS_LABELS: Mapping[PriceClass, str] = {
    "low": "Under €250",
    "mid": "€250–€1,500",
    "lab": "Over €1,500 / institutional",
    "software": "Software / open protocol",
    "unknown": "Price unavailable",
}


#: Data-driven hardware qualification records. Empty today: every implemented
#: adapter sits honestly at rung 1 (``adapter_implemented``) until physical
#: testing records are published.
QUALIFICATION_RECORDS: Mapping[DeviceType, QualificationRecord] = {}

# The EE-410 takes electrode pairs for bipolar EEG. Its BrainFlow descriptor
# groups those rows as EMG. No scalp montage is implied by this placement.
# ANT Neuro EE-41x/43x user manual, revision 3 (2024-04-18), pp. 11, 22-23.
# https://academy.ant-neuro.com/web/content/43640?download=true&unique=a21de9560002f0fd339ffa6f64f128055b5fab71
KNIGHT_MODELS = (DeviceType.NEUROPAWN_KNIGHT, DeviceType.NEUROPAWN_KNIGHT_IMU)

EXPLORE_MODELS = (
    DeviceType.MENTALAB_EXPLORE_4,
    DeviceType.MENTALAB_EXPLORE_8,
    DeviceType.MENTALAB_EXPLORE_PLUS_8,
    DeviceType.MENTALAB_EXPLORE_PLUS_32,
)

SYNCHRONI_MODELS = tuple(item.device for item in SYNCHRONI_RECORDINGS.values())
SYNCHRONI_ECG = tuple(item.device for item in SYNCHRONI_RECORDINGS.values() if item.ecg)

EEGO_MODELS = (
    DeviceType.ANT_NEURO_EE_410,
    DeviceType.ANT_NEURO_EE_411,
    DeviceType.ANT_NEURO_EE_430,
    DeviceType.ANT_NEURO_EE_211,
    DeviceType.ANT_NEURO_EE_212,
    DeviceType.ANT_NEURO_EE_213,
    DeviceType.ANT_NEURO_EE_214,
    DeviceType.ANT_NEURO_EE_215,
    DeviceType.ANT_NEURO_EE_221,
    DeviceType.ANT_NEURO_EE_222,
    DeviceType.ANT_NEURO_EE_223,
    DeviceType.ANT_NEURO_EE_224,
    DeviceType.ANT_NEURO_EE_225,
    DeviceType.ANT_NEURO_EE_511,
)

# These local boards share inputs. Only OpenBCI also supports assignment to EOG.
OPENBCI_MODELS = (
    DeviceType.OPENBCI_CYTON,
    DeviceType.OPENBCI_CYTON_DAISY,
    DeviceType.OPENBCI_GANGLION,
    DeviceType.OPENBCI_GANGLION_NATIVE,
)
SHARED_EEG_MODELS = (
    *EXPLORE_MODELS,
    DeviceType.FREEEEG32,
    DeviceType.FREEEEG128,
    DeviceType.IRONBCI_32,
    *OPENBCI_MODELS,
)

#: Editorial price-class hints for every real-product catalogue device (EU retail
#: baseline, checked 2026-12-03). Unlisted generic or synthetic devices default
#: to ``"software"``.
DEVICE_PRICE_CLASSES: Mapping[DeviceType, PriceClass] = {
    DeviceType.OPENBCI_CYTON: "mid",
    DeviceType.OPENBCI_CYTON_DAISY: "lab",
    DeviceType.OPENBCI_GANGLION: "mid",
    DeviceType.OPENBCI_GANGLION_NATIVE: "mid",
    DeviceType.MUSE_2: "mid",
    DeviceType.MUSE_S: "mid",
    DeviceType.MUSE_2016: "unknown",
    DeviceType.MUSE_2016_BLED: "unknown",
    DeviceType.MUSE_S_BLED: "unknown",
    DeviceType.MUSE_2_BLED: "unknown",
    DeviceType.CALLIBRI_EEG: "unknown",
    DeviceType.CALLIBRI_EMG: "unknown",
    DeviceType.CALLIBRI_ECG: "unknown",
    **{model: "unknown" for model in (*EXPLORE_MODELS, *KNIGHT_MODELS)},
    DeviceType.FREEEEG32: "unknown",
    DeviceType.FREEEEG128: "unknown",
    DeviceType.IRONBCI_32: "unknown",
    **{model: "unknown" for model in EEGO_MODELS},
    **{model: "unknown" for model in SYNCHRONI_MODELS},
    DeviceType.PIEEG: "unknown",
    DeviceType.ENOPHONE: "unknown",
    DeviceType.BRAINBIT: "mid",
    DeviceType.BRAINBIT_BLED: "mid",
    DeviceType.NEUROSITY_CROWN: "mid",
    DeviceType.UNICORN_HYBRID_BLACK: "mid",
    DeviceType.EMOTIV_EPOC_X: "mid",
    DeviceType.EMOTIV_INSIGHT: "mid",
    DeviceType.FOCUSCALM: "low",
    DeviceType.MENDI_FNIRS: "mid",
    DeviceType.OURA_RING: "mid",
    DeviceType.WHOOP_BAND: "mid",
    DeviceType.POLAR_H10: "low",
    DeviceType.POLAR_VERITY: "low",
    DeviceType.MOVESENSE_HR2: "low",
    DeviceType.MOVESENSE_FLASH: "mid",
    DeviceType.FITBIT: "low",
    DeviceType.GARMIN: "mid",
    DeviceType.SAMSUNG_HEALTH: "mid",
    DeviceType.HUAWEI_HEALTH: "mid",
    DeviceType.APPLE_WATCH: "mid",
    DeviceType.WITHINGS: "mid",
    DeviceType.EIGHTSLEEP: "lab",
    DeviceType.TERRA_UNIFIED: "software",
    DeviceType.GFORCE_PRO: "unknown",
    DeviceType.GFORCE_DUAL: "unknown",
    DeviceType.EMOTIBIT: "mid",
    # Shimmer3 GSR+ (hardware version 3): EUR 514 on Shimmer's own product page as archived on
    # 2023-12-27 (web.archive.org/web/20231227031019/https://shimmersensing.com/product/
    # shimmer3-gsr-unit/, retrieved 2026-12-05). The live page now sells the Shimmer3R, which
    # BrainFlow 5.24.0 refuses, so its price is not used.
    DeviceType.SHIMMER3_GSR_PLUS: "mid",
    DeviceType.HEARTMATH: "low",
    DeviceType.SPIRE: "lab",
    DeviceType.LIEF: "mid",
    DeviceType.APOLLO_NEURO: "mid",
    DeviceType.DEXCOM: "low",
    DeviceType.FREESTYLE_LIBRE: "low",
}

PAGE_TITLE = "Sensory Body Map — Fluctara"
PAGE_DESCRIPTION = (
    "Anatomical map of Fluctara sensory measurements, outputs, five closed-loop "
    "pathways, and honest device catalogue status."
)


def hardware_evidence_notice(records: Mapping[DeviceType, QualificationRecord]) -> str:
    """Describe the qualification evidence used for this catalogue render."""
    if any(record.qualifies(DEVICE_CATALOG[dt]) for dt, record in records.items()):
        return "Hardware qualification requires independent evidence."
    return "No physical device has been verified yet."


def hardware_boundary_text(records: Mapping[DeviceType, QualificationRecord]) -> str:
    """Distinguish software support, hardware evidence and the non-medical boundary."""
    return (
        f"Adapter ready means the software exists. {hardware_evidence_notice(records)} "
        "Simulations use test signals. Planned features are unavailable. "
        "Fluctara is not a medical device and does not diagnose, treat, cure, or prevent disease."
    )


HARDWARE_EVIDENCE_NOTICE = hardware_evidence_notice(QUALIFICATION_RECORDS)
BOUNDARY_TEXT = hardware_boundary_text(QUALIFICATION_RECORDS)
MANUFACTURER_DISCLAIMER = (
    "Manufacturer names and links identify the devices. No affiliation or endorsement is implied."
)
MANUFACTURER_LINK_HINT = "opens the manufacturer's site"

#: Plain customer-facing labels for each canonical ``IntegrationStatus`` value.
PLAIN_STATUS_LABELS: Mapping[str, str] = {
    IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value: (
        "Adapter ready · hardware unverified"
    ),
    IntegrationStatus.SIMULATED.value: "simulated · synthetic test signal",
    IntegrationStatus.OPERATOR_ACCESS_REQUIRED.value: "operator access required · not integrated",
    IntegrationStatus.NOT_INTEGRATED.value: "planned · not integrated yet",
}

#: Plain customer-facing labels for each ``DeviceTransport`` value.
TRANSPORT_LABELS: Mapping[str, str] = {
    "synthetic": "Synthetic generator",
    "brainflow_local": "Local BrainFlow",
    "lsl_local": "Local Lab Streaming Layer (LSL)",
    "web_bluetooth": "Web Bluetooth",
    "web_serial": "Web Serial",
    "web_usb": "WebUSB",
    "emotiv_cortex_local": "Emotiv Cortex (local)",
    "cloud_oauth": "Cloud OAuth",
    "vendor_sdk": "Vendor SDK",
    "companion_app": "Companion app",
    "none": "No published transport",
}

#: Synthetic test-only catalogue entries that never receive a manufacturer link.
SYNTHETIC_CATALOG_DEVICES: frozenset[DeviceType] = frozenset(
    {
        DeviceType.SYNTHETIC_EEG,
        DeviceType.SYNTHETIC_HR,
    }
)
#: Catalogue entries that are not a single manufacturer's hardware or platform product
#: (synthetic signals plus open/generic protocol transports) and carry no vendor link.
NON_PRODUCT_CATALOG_DEVICES: frozenset[DeviceType] = SYNTHETIC_CATALOG_DEVICES | frozenset(
    {
        DeviceType.GENERIC_BLE_HR,
        DeviceType.GENERIC_BLE_PLX,
        DeviceType.GENERIC_BLE_THERMOMETER,
        DeviceType.LSL_STREAM,
    }
)


@dataclass(frozen=True)
class ManufacturerLink:
    """Editorial manufacturer product-page link for one real-product catalogue device."""

    manufacturer: str
    url: str
    allowed_host: str
    checked_date: str
    page_kind: Literal["product", "home", "project"] = "product"
    model_note: str = ""

    def to_dict(self) -> dict[str, str]:
        """Serialise one manufacturer link into the body-map snapshot."""
        payload = {
            "manufacturer": self.manufacturer,
            "url": self.url,
            "hint": MANUFACTURER_LINK_HINT,
        }
        if self.model_note:
            payload["model_note"] = self.model_note
        return payload


#: Editorial links for every real-product device in ``fluctara.devices.catalog``.
#: Keep these links separate from the device contract. Each entry records its own
#: review date and a direct HTTPS address without sales or tracking parameters.
MANUFACTURER_LINKS: Mapping[DeviceType, ManufacturerLink] = {
    DeviceType.OPENBCI_CYTON: ManufacturerLink(
        manufacturer="OpenBCI",
        url="https://shop.openbci.com/products/cyton-biosensing-board-8-channel",
        allowed_host="shop.openbci.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.OPENBCI_CYTON_DAISY: ManufacturerLink(
        manufacturer="OpenBCI",
        url="https://shop.openbci.com/products/cyton-daisy-biosensing-boards-16-channel",
        allowed_host="shop.openbci.com",
        checked_date="2026-12-12",
        page_kind="product",
    ),
    DeviceType.OPENBCI_GANGLION: ManufacturerLink(
        manufacturer="OpenBCI",
        url="https://shop.openbci.com/products/ganglion-board",
        allowed_host="shop.openbci.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.OPENBCI_GANGLION_NATIVE: ManufacturerLink(
        manufacturer="OpenBCI",
        url="https://shop.openbci.com/products/ganglion-board",
        allowed_host="shop.openbci.com",
        checked_date="2026-12-03",
        page_kind="product",
        model_note="Firmware 3 via the host BLE adapter. Enter the board's exact MAC address.",
    ),
    DeviceType.MUSE_2: ManufacturerLink(
        manufacturer="Muse (Interaxon)",
        url="https://choosemuse.com/products/muse-2",
        allowed_host="choosemuse.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.MUSE_S: ManufacturerLink(
        manufacturer="Muse (Interaxon)",
        url="https://ca.choosemuse.com/pages/muse-s-gen2",
        allowed_host="ca.choosemuse.com",
        checked_date="2026-12-30",
        page_kind="product",
        model_note="Muse S (Gen 2). Muse S Athena (board 67) supports file playback only.",
    ),
    DeviceType.MUSE_2016: ManufacturerLink(
        manufacturer="Muse (Interaxon)",
        url="https://choosemuse.com/",
        allowed_host="choosemuse.com",
        checked_date="2026-12-24",
        page_kind="home",
        model_note=("Legacy Muse 2016. Local Bluetooth Low Energy. EEG and motion only."),
    ),
    DeviceType.MUSE_S_BLED: ManufacturerLink(
        manufacturer="Muse (Interaxon)",
        url="https://ca.choosemuse.com/pages/muse-s-gen2",
        allowed_host="ca.choosemuse.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note="Muse S (Gen 2) with BLED112. Athena supports file playback only.",
    ),
    DeviceType.MUSE_2_BLED: ManufacturerLink(
        manufacturer="Muse (Interaxon)",
        url="https://choosemuse.com/products/muse-2",
        allowed_host="choosemuse.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note="Muse 2 with a separate BLED112 dongle.",
    ),
    DeviceType.MUSE_2016_BLED: ManufacturerLink(
        manufacturer="Muse (Interaxon)",
        url="https://choosemuse.com/",
        allowed_host="choosemuse.com",
        checked_date="2026-12-24",
        page_kind="home",
        model_note=(
            "Legacy Muse 2016. The BLED112 dongle needs a serial port. EEG and motion only."
        ),
    ),
    DeviceType.CALLIBRI_EEG: ManufacturerLink(
        manufacturer="BrainBit",
        url="https://brainbit.com/hardware-solutions/callibri-sensors/",
        allowed_host="brainbit.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note=(
            "Callibri Yellow in EEG mode. Select one mode at a time. The link covers "
            "the Callibri family."
        ),
    ),
    DeviceType.CALLIBRI_EMG: ManufacturerLink(
        manufacturer="BrainBit",
        url="https://brainbit.com/hardware-solutions/callibri-sensors/",
        allowed_host="brainbit.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note=(
            "Callibri Yellow in EMG mode. Select one mode at a time. The link covers "
            "the Callibri family."
        ),
    ),
    DeviceType.CALLIBRI_ECG: ManufacturerLink(
        manufacturer="BrainBit",
        url="https://brainbit.com/hardware-solutions/callibri-sensors/",
        allowed_host="brainbit.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note=(
            "Callibri Yellow in ECG mode. Select one mode at a time. The link covers "
            "the Callibri family."
        ),
    ),
    **{
        model: ManufacturerLink(
            manufacturer="Mentalab",
            url="https://mentalab.com/about/",
            allowed_host="mentalab.com",
            checked_date="2026-12-24",
            page_kind="home",
            model_note=(
                "Use the legacy classic Bluetooth interface with all inputs at 250 Hz. "
                "Assign one signal per electrode. Explore Pro, BLE and USB are excluded."
            ),
        )
        for model in EXPLORE_MODELS
    },
    DeviceType.FREEEEG32: ManufacturerLink(
        manufacturer="NeuroIDSS",
        url="https://github.com/neuroidss/FreeEEG32-beta",
        allowed_host="github.com",
        checked_date="2026-12-24",
        page_kind="project",
        model_note=(
            "Open hardware project. Serial input. Assign each shared row to EEG, EMG or ECG."
        ),
    ),
    DeviceType.FREEEEG128: ManufacturerLink(
        manufacturer="NeuroIDSS",
        url="https://github.com/neuroidss/FreeEEG128-alpha",
        allowed_host="github.com",
        checked_date="2026-12-24",
        page_kind="project",
        model_note=(
            "Open hardware project. Serial input. Assign each shared row to EEG, EMG or ECG."
        ),
    ),
    DeviceType.IRONBCI_32: ManufacturerLink(
        manufacturer="PiEEG",
        url="https://www.pieeg.com/store/ironbci-32",
        allowed_host="www.pieeg.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note=("IronBCI32 only. Serial input. Assign each shared row to EEG, EMG or ECG."),
    ),
    **{
        model: ManufacturerLink(
            manufacturer="ANT Neuro",
            url="https://www.ant-neuro.com/products/eeg-solutions",
            allowed_host="www.ant-neuro.com",
            checked_date="2026-12-24",
            page_kind="product",
            model_note=(
                (
                    "EE-410 has eight bipolar inputs for electrode pairs. BrainFlow labels "
                    "these rows as EMG. "
                    if model is DeviceType.ANT_NEURO_EE_410
                    else "Electrode placement depends on the cap and recording setup. "
                )
                + "Rates shown are BrainFlow defaults. Recording and playback are unavailable "
                "because the same rows can contain volts or ohms."
            ),
        )
        for model in EEGO_MODELS
    },
    **{
        model: ManufacturerLink(
            manufacturer="OYMotion",
            url="https://github.com/oymotion/SynchroniSDKPython",
            allowed_host="github.com",
            checked_date="2026-12-26",
            page_kind="project",
            model_note=(
                "Local file replay only. Live connection disabled. "
                "Check the original board ID. The file omits sample loss flags."
                + (" ECG timing relative to EEG is unverified." if model in SYNCHRONI_ECG else "")
            ),
        )
        for model in SYNCHRONI_MODELS
    },
    DeviceType.PIEEG: ManufacturerLink(
        manufacturer="PiEEG",
        url="https://www.pieeg.com/store/pieeg",
        allowed_host="www.pieeg.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note=(
            "PiEEG-8 for Raspberry Pi. BrainFlow 5.24.0 loses EEG polarity. "
            "Recording and playback are unavailable."
        ),
    ),
    **{
        model: ManufacturerLink(
            manufacturer="NeuroPawn",
            url="https://docs.neuropawn.tech/knight-board/data-format/",
            allowed_host="docs.neuropawn.tech",
            checked_date="2026-12-25",
            page_kind="project",
            model_note=(
                f"Confirm {size}-byte packets at 125 Hz before connecting over USB serial. "
                "Startup enables eight EEG inputs at gain 12."
            ),
        )
        for model, size in zip(KNIGHT_MODELS, (21, 57), strict=True)
    },
    DeviceType.ENOPHONE: ManufacturerLink(
        manufacturer="ENO",
        url="https://www.eno.fm/",
        allowed_host="www.eno.fm",
        checked_date="2026-12-24",
        page_kind="home",
        model_note="Original Enophone. Pair via Bluetooth before connecting to local BrainFlow.",
    ),
    DeviceType.BRAINBIT: ManufacturerLink(
        manufacturer="BrainBit",
        url="https://brainbit.com/hardware-solutions/brainbit-headband/",
        allowed_host="brainbit.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note="Original four-channel headband. Use local Bluetooth on Windows or macOS.",
    ),
    DeviceType.BRAINBIT_BLED: ManufacturerLink(
        manufacturer="BrainBit",
        url="https://brainbit.com/hardware-solutions/brainbit-headband/",
        allowed_host="brainbit.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note=(
            "Same headband with a BLED112 dongle. This legacy driver requires a serial port."
        ),
    ),
    DeviceType.NEUROSITY_CROWN: ManufacturerLink(
        manufacturer="Neurosity",
        url="https://neurosity.co/crown",
        allowed_host="neurosity.co",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.UNICORN_HYBRID_BLACK: ManufacturerLink(
        manufacturer="g.tec medical engineering",
        url="https://www.gtec.at/product/unicorn-hybrid-black-bci-platform/",
        allowed_host="www.gtec.at",
        checked_date="2026-12-05",
        page_kind="product",
    ),
    DeviceType.EMOTIV_EPOC_X: ManufacturerLink(
        manufacturer="EMOTIV",
        url="https://www.emotiv.com/epoc-x",
        allowed_host="www.emotiv.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.EMOTIV_INSIGHT: ManufacturerLink(
        manufacturer="EMOTIV",
        url="https://www.emotiv.com/insight",
        allowed_host="www.emotiv.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.FOCUSCALM: ManufacturerLink(
        manufacturer="FocusCalm (BrainCo)",
        url="https://focuscalm.com/",
        allowed_host="focuscalm.com",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.MENDI_FNIRS: ManufacturerLink(
        manufacturer="Mendi",
        url="https://www.mendi.io/products/mendi",
        allowed_host="www.mendi.io",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.OURA_RING: ManufacturerLink(
        manufacturer="Oura",
        model_note="Oura import requires OAuth consent. No live stream.",
        url="https://ouraring.com/",
        allowed_host="ouraring.com",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.WHOOP_BAND: ManufacturerLink(
        manufacturer="WHOOP",
        model_note="WHOOP import requires OAuth consent. No live stream.",
        url="https://www.whoop.com/",
        allowed_host="www.whoop.com",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.POLAR_H10: ManufacturerLink(
        manufacturer="Polar",
        url="https://www.polar.com/en/sensors/h10-heart-rate-sensor",
        allowed_host="www.polar.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.POLAR_VERITY: ManufacturerLink(
        manufacturer="Polar",
        url="https://www.polar.com/en/products/accessories/polar-verity-sense",
        allowed_host="www.polar.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.MOVESENSE_HR2: ManufacturerLink(
        manufacturer="Movesense",
        model_note="Python decoder only. GSP browser pairing is unavailable.",
        url="https://www.movesense.com/product/movesense-sensor-hr2/",
        allowed_host="www.movesense.com",
        checked_date="2026-12-30",
        page_kind="product",
    ),
    DeviceType.MOVESENSE_FLASH: ManufacturerLink(
        manufacturer="Movesense",
        model_note="Python decoder only. GSP browser pairing is unavailable.",
        url="https://www.movesense.com/product/movesense-flash/",
        allowed_host="www.movesense.com",
        checked_date="2026-12-30",
        page_kind="product",
    ),
    DeviceType.FITBIT: ManufacturerLink(
        manufacturer="Google Fitbit",
        model_note="Google Health import requires fresh Google OAuth consent. No live stream.",
        url="https://store.google.com/category/watches_trackers",
        allowed_host="store.google.com",
        checked_date="2026-12-30",
        page_kind="product",
    ),
    DeviceType.GARMIN: ManufacturerLink(
        manufacturer="Garmin",
        url="https://www.garmin.com/en-GB/c/wearables-smartwatches/",
        allowed_host="www.garmin.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.SAMSUNG_HEALTH: ManufacturerLink(
        manufacturer="Samsung",
        url="https://www.samsung.com/uk/apps/samsung-health/",
        allowed_host="www.samsung.com",
        checked_date="2026-12-30",
        page_kind="product",
    ),
    DeviceType.HUAWEI_HEALTH: ManufacturerLink(
        manufacturer="Huawei",
        url="https://consumer.huawei.com/en/mobileservices/health/",
        allowed_host="consumer.huawei.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.APPLE_WATCH: ManufacturerLink(
        manufacturer="Apple",
        url="https://www.apple.com/watch/",
        allowed_host="www.apple.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.WITHINGS: ManufacturerLink(
        manufacturer="Withings",
        model_note="Withings import requires OAuth consent. No live stream.",
        url="https://www.withings.com/",
        allowed_host="www.withings.com",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.EIGHTSLEEP: ManufacturerLink(
        manufacturer="Eight Sleep",
        url="https://www.eightsleep.com/",
        allowed_host="www.eightsleep.com",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.TERRA_UNIFIED: ManufacturerLink(
        manufacturer="Terra",
        url="https://tryterra.co/",
        allowed_host="tryterra.co",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.GFORCE_PRO: ManufacturerLink(
        manufacturer="OYMotion",
        url="https://developer.oymotion.com/gForcePro/gForcePro/",
        allowed_host="developer.oymotion.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note=(
            "Armband with 8 surface EMG channels. Windows drivers return raw counts. "
            "Recording and playback are unavailable."
        ),
    ),
    DeviceType.GFORCE_DUAL: ManufacturerLink(
        manufacturer="OYMotion",
        url="https://www.oymotion.com/en/product51/171",
        allowed_host="www.oymotion.com",
        checked_date="2026-12-24",
        page_kind="product",
        model_note=(
            "Wristband with 2 surface EMG channels. Windows drivers return raw counts. "
            "Recording and playback are unavailable."
        ),
    ),
    DeviceType.EMOTIBIT: ManufacturerLink(
        manufacturer="EmotiBit",
        model_note=(
            "Live connections are disabled pending a BrainFlow driver update. "
            "Existing recordings can still be played back."
        ),
        url="https://www.emotibit.com/",
        allowed_host="www.emotibit.com",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.SHIMMER3_GSR_PLUS: ManufacturerLink(
        manufacturer="Shimmer",
        url="https://www.shimmersensing.com/",
        allowed_host="www.shimmersensing.com",
        checked_date="2026-12-05",
        page_kind="home",
        model_note=(
            "Only the original Shimmer3 GSR+ (hardware version 3) works; BrainFlow 5.24.0 "
            "refuses the current Shimmer3R."
        ),
    ),
    DeviceType.HEARTMATH: ManufacturerLink(
        manufacturer="HeartMath",
        url="https://www.heartmath.com/products/",
        allowed_host="www.heartmath.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.SPIRE: ManufacturerLink(
        manufacturer="Wellinks (Spire)",
        url="https://www.wellinks.com/spire",
        allowed_host="www.wellinks.com",
        checked_date="2026-12-03",
        page_kind="product",
    ),
    DeviceType.LIEF: ManufacturerLink(
        manufacturer="Lief Therapeutics",
        url="https://lief.ai/",
        allowed_host="lief.ai",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.APOLLO_NEURO: ManufacturerLink(
        manufacturer="Apollo Neuroscience",
        url="https://apolloneuro.com/",
        allowed_host="apolloneuro.com",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.DEXCOM: ManufacturerLink(
        manufacturer="Dexcom",
        url="https://www.dexcom.com/",
        allowed_host="www.dexcom.com",
        checked_date="2026-12-03",
        page_kind="home",
    ),
    DeviceType.FREESTYLE_LIBRE: ManufacturerLink(
        manufacturer="Abbott FreeStyle Libre",
        url="https://www.freestyle.abbott/",
        allowed_host="www.freestyle.abbott",
        checked_date="2026-12-03",
        page_kind="home",
    ),
}


@dataclass(frozen=True)
class MarkerPlacement:
    """Anatomical SVG coordinates and peripheral callout anchor for one view."""

    x: float
    y: float
    lx: float
    ly: float
    align: Literal["start", "end"]
    x2: float | None = None
    y2: float | None = None
    waypoints: tuple[tuple[float, float], ...] = ()
    scale: float = 1.0

    def to_dict(self) -> dict[str, object]:
        """Serialise marker geometry into the JSON payload format."""
        payload: dict[str, object] = {
            "x": self.x,
            "y": self.y,
            "lx": self.lx,
            "ly": self.ly,
            "align": self.align,
        }
        if self.x2 is not None and self.y2 is not None:
            payload["x2"] = self.x2
            payload["y2"] = self.y2
        if self.waypoints:
            payload["waypoints"] = [[wx, wy] for wx, wy in self.waypoints]
        if self.scale != 1.0:
            payload["scale"] = self.scale
        return payload


@dataclass(frozen=True)
class RuntimeDeviceEntry:
    """Non-catalogue browser/runtime interface or planned roadmap entry."""

    name: str
    public_status: PublicStatus
    integration: str
    detail: str

    def to_dict(self) -> dict[str, object]:
        """Serialise one non-catalogue runtime or roadmap entry."""
        plain = (
            "adapter implemented · browser or runtime route"
            if self.public_status == "works_today"
            else "simulated · synthetic test signal"
            if self.public_status == "simulated"
            else "planned · not integrated yet"
        )
        return {
            "name": self.name,
            "display_name": self.name,
            "source": "runtime",
            "device_type": None,
            "integration": self.integration,
            "public_status": self.public_status,
            "status_plain": plain,
            "detail": self.detail,
            "technical_detail": f"source=runtime · status={self.integration}",
        }


@dataclass(frozen=True)
class InterfaceSpec:
    """Definition of one anatomical body-map site and its catalogue bindings."""

    id: str
    site: str
    modality: str
    direction: Direction
    short_label: str
    wave_kind: str
    summary: str
    note: str
    views: tuple[BodyView, ...]
    front: MarkerPlacement | None = None
    back: MarkerPlacement | None = None
    catalog_devices: tuple[DeviceType, ...] = ()
    catalog_modality_filter: str = ""
    runtime_devices: tuple[RuntimeDeviceEntry, ...] = ()
    fallback_status: PublicStatus = "planned"


@dataclass(frozen=True)
class LoopSpec:
    """Definition of one closed-loop Measure -> Decide -> Act pathway."""

    id: str
    name: str
    badge: str
    source_id: str
    target_id: str
    decision_x: int
    decision_y: int
    decision_title: str
    decision_sub: str
    gate: str
    worklet_slot: int | None
    worklet_mode: str
    routing_tier: str
    max_latency_ms: int | None
    steps: tuple[str, str, str]
    secondary_source_id: str | None = None
    secondary_target_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialise one feedback loop into the ``fluctara.body-map.v1`` contract."""
        payload: dict[str, object] = {
            "id": self.id,
            "name": self.name,
            "badge": self.badge,
            "from": self.source_id,
            "to": self.target_id,
            "decision_pos": {"x": self.decision_x, "y": self.decision_y},
            "decision_title": self.decision_title,
            "decision_sub": self.decision_sub,
            "gate": self.gate,
            "worklet_slot": self.worklet_slot,
            "worklet_mode": self.worklet_mode,
            "routing_tier": self.routing_tier,
            "max_latency_ms": self.max_latency_ms,
            "steps": list(self.steps),
        }
        if self.secondary_source_id is not None:
            payload["secondary_from"] = self.secondary_source_id
        if self.secondary_target_id is not None:
            payload["secondary_to"] = self.secondary_target_id
        return payload


STATUS_LABELS: Mapping[PublicStatus, Mapping[str, str]] = {
    "works_today": {
        "label": PLAIN_STATUS_LABELS[IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value],
        "glyph": "✓",
        "catalog": IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
        "meaning": "Adapter implemented; hardware not yet qualified.",
    },
    "simulated": {
        "label": "Simulated",
        "glyph": "◈",
        "catalog": IntegrationStatus.SIMULATED.value,
        "meaning": "Synthetic server/browser signal for demonstration and testing.",
    },
    "planned": {
        "label": "Planned",
        "glyph": "○",
        "catalog": IntegrationStatus.NOT_INTEGRATED.value,
        "meaning": "Not built yet; shown for architectural transparency.",
    },
}


INTERFACE_SPECS: tuple[InterfaceSpec, ...] = (
    # ── MEASUREMENTS (15) ──
    InterfaceSpec(
        id="scalp-eeg",
        site="Scalp",
        modality="EEG",
        direction="measures",
        short_label="EEG (Scalp)",
        wave_kind="eeg",
        summary=(
            "Multi-channel scalp electroencephalography (10–20 landmarks) feeding Tier-1 "
            "sub-cycle cortical loops (SWS PLAS slot 0, θ–γ PAC slot 1) and spectral inspection."
        ),
        note=(
            "No physical EEG transport has passed timing qualification yet. Tier 1 requires "
            "measured audio latency and a sensor-to-ear total of at most 40 ms. "
            "Bluetooth A2DP is refused."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=230, y=58, lx=428, ly=44, align="start"),
        back=MarkerPlacement(x=230, y=72, lx=428, ly=54, align="start"),
        catalog_devices=(
            *OPENBCI_MODELS,
            DeviceType.MUSE_2,
            DeviceType.MUSE_S,
            DeviceType.MUSE_2016,
            DeviceType.MUSE_2016_BLED,
            DeviceType.MUSE_S_BLED,
            DeviceType.MUSE_2_BLED,
            DeviceType.CALLIBRI_EEG,
            *EXPLORE_MODELS,
            DeviceType.FREEEEG32,
            DeviceType.FREEEEG128,
            DeviceType.IRONBCI_32,
            *EEGO_MODELS,
            *SYNCHRONI_MODELS,
            DeviceType.PIEEG,
            *KNIGHT_MODELS,
            DeviceType.ENOPHONE,
            DeviceType.BRAINBIT,
            DeviceType.BRAINBIT_BLED,
            DeviceType.NEUROSITY_CROWN,
            DeviceType.UNICORN_HYBRID_BLACK,
            DeviceType.LSL_STREAM,
            DeviceType.SYNTHETIC_EEG,
            DeviceType.EMOTIV_EPOC_X,
            DeviceType.EMOTIV_INSIGHT,
            DeviceType.FOCUSCALM,
        ),
    ),
    InterfaceSpec(
        id="forehead-fnirs",
        site="Forehead",
        modality="fNIRS",
        direction="measures",
        short_label="fNIRS",
        wave_kind="slow",
        summary=(
            "Prefrontal functional near-infrared spectroscopy (haemodynamic oxygenation trend)."
        ),
        note="Not built yet. Shown in the catalogue with honest not_integrated status.",
        views=("front",),
        front=MarkerPlacement(x=212, y=81, lx=32, ly=44, align="end"),
        catalog_devices=(DeviceType.MENDI_FNIRS,),
    ),
    InterfaceSpec(
        id="forehead-ppg",
        site="Forehead",
        modality="PPG (Frontal)",
        direction="measures",
        short_label="PPG (Headband)",
        wave_kind="ppg",
        summary=(
            "Optical photoplethysmography sampled at the forehead headband site alongside EEG."
        ),
        note="Safari, iOS WebKit, and Firefox require a native host bridge for BLE transports.",
        views=("front",),
        front=MarkerPlacement(x=248, y=81, lx=428, ly=94, align="start"),
        catalog_devices=(DeviceType.MUSE_2, DeviceType.MUSE_S),
        catalog_modality_filter="64 Hz 24-bit optical PPG over Web Bluetooth 0xFE8D.",
    ),
    InterfaceSpec(
        id="head-imu",
        site="Head",
        modality="Head Motion (IMU)",
        direction="measures",
        short_label="Head IMU",
        wave_kind="motion",
        summary=(
            "Head-mounted inertial measurement unit used for motion artefact flagging "
            "and posture awareness."
        ),
        note=(
            "Feeds signal-quality annotations on fluctara.frame.v1 rather than clinical "
            "motion diagnostics."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=269, y=86, lx=428, ly=144, align="start"),
        back=MarkerPlacement(x=269, y=86, lx=428, ly=116, align="start"),
        catalog_devices=(
            DeviceType.MUSE_2,
            DeviceType.MUSE_S,
            DeviceType.MUSE_2016,
            DeviceType.MUSE_2016_BLED,
            DeviceType.MUSE_S_BLED,
            DeviceType.MUSE_2_BLED,
        ),
        catalog_modality_filter="Head motion at 52 Hz. Muse 2016 uses local BrainFlow only.",
    ),
    InterfaceSpec(
        id="eyes-gaze",
        site="Eyes",
        modality="Electrooculography (EOG) & optical gaze",
        direction="measures",
        short_label="Eye EOG",
        wave_kind="step",
        summary=(
            "Electrooculography records voltage changes associated with eye movement. "
            "Assign an OpenBCI input to EOG in local BrainFlow for this connection."
        ),
        note=(
            "EOG provides raw voltage only. Optical gaze direction, pupil size, blink and "
            "saccade tracking remain planned. Visual output runs independently."
        ),
        views=("front",),
        front=MarkerPlacement(x=249, y=105, lx=428, ly=194, align="start"),
        catalog_devices=OPENBCI_MODELS,
        catalog_modality_filter="Raw EOG from an assigned input. No gaze or pupil measurements.",
        runtime_devices=(
            RuntimeDeviceEntry(
                name="Optical gaze and pupil tracking",
                public_status="planned",
                integration=IntegrationStatus.NOT_INTEGRATED.value,
                detail=(
                    "Planned local processing of eye movements with no remote upload. "
                    "This optical interface is separate from the electrical EOG recording."
                ),
            ),
        ),
    ),
    InterfaceSpec(
        id="face-expression",
        site="Face & Body",
        modality="Bodily Expression",
        direction="measures",
        short_label="Bodily Expression",
        wave_kind="slow",
        summary=(
            "Planned multimodal tracking of facial micro-expression, tension, and "
            "full-body postural expression."
        ),
        note=(
            "Not built yet. Explicit consent and local processing boundaries apply "
            "before implementation."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=196, y=134, lx=32, ly=194, align="end"),
        back=MarkerPlacement(x=192, y=186, lx=32, ly=214, align="end"),
        runtime_devices=(
            RuntimeDeviceEntry(
                name="Facial & Postural Expression Pipeline (Owner roadmap)",
                public_status="planned",
                integration=IntegrationStatus.NOT_INTEGRATED.value,
                detail=(
                    "Planned: not built yet; local-only processing boundary required before "
                    "any capture."
                ),
            ),
        ),
    ),
    InterfaceSpec(
        id="mouth-breath",
        site="Mouth & Nose",
        modality="Acoustic Breath Phase",
        direction="measures",
        short_label="Acoustic Breath",
        wave_kind="breath",
        summary=(
            "In-app acoustic breath phase detector using the local microphone "
            "(acoustic-breath-bus.ts) to track inhalation and exhalation cycles "
            "without extra hardware."
        ),
        note=(
            "Runs locally in-browser; microphone audio stays on-device and never "
            "leaves the session."
        ),
        views=("front",),
        front=MarkerPlacement(x=230, y=136, lx=428, ly=244, align="start"),
        runtime_devices=(
            RuntimeDeviceEntry(
                name="In-App Microphone Acoustic Breath Detector",
                public_status="works_today",
                integration=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
                detail=(
                    "Implemented in fluctara-app (acoustic-breath-bus.ts) feeding "
                    "Worklet Slot 3 and the Breath Pacer loop."
                ),
            ),
        ),
    ),
    InterfaceSpec(
        id="chest-motion",
        site="Chest (Upper)",
        modality="Chest Motion (Accel)",
        direction="measures",
        short_label="Chest Accel",
        wave_kind="motion",
        summary=(
            "3-axis and 9-axis chest-strap inertial sensing for posture, breathing chest-wall "
            "excursion, and motion artefact gating."
        ),
        note=(
            "Polar H10 can send motion alongside ECG. FLUCTARA can decode Movesense GATT "
            "SensorData frames, but browser pairing for that protocol is unavailable."
        ),
        views=("front",),
        front=MarkerPlacement(x=230, y=226, lx=32, ly=244, align="end"),
        catalog_devices=(
            DeviceType.POLAR_H10,
            DeviceType.MOVESENSE_HR2,
            DeviceType.MOVESENSE_FLASH,
        ),
        catalog_modality_filter=(
            "Polar H10 supports 25–200 Hz on three axes. The browser requests 200 Hz. "
            "The Python decoder reads 13–208 Hz nine-axis motion from Movesense GSP."
        ),
    ),
    InterfaceSpec(
        id="chest-ecg",
        site="Chest (Precordium)",
        modality="ECG & Beat-to-Beat (RR/IBI)",
        direction="measures",
        short_label="ECG & IBI",
        wave_kind="ecg",
        summary=(
            "FLUCTARA derives R–R intervals from the Polar H10 single-lead ECG. The "
            "0.1 Hz RSA and Server Macro examples use beat intervals."
        ),
        note=(
            "Callibri ECG and serial boards provide voltage only. Assign ECG inputs in local "
            "BrainFlow for Explore, FreeEEG, IronBCI or OpenBCI. Movesense HR2 and Flash "
            "have a Python decoder only. The MD model is excluded. Polar AccessLink "
            "imports saved sleep and exercise readings."
        ),
        views=("front",),
        front=MarkerPlacement(x=252, y=268, lx=428, ly=294, align="start"),
        catalog_devices=(
            DeviceType.POLAR_H10,
            DeviceType.MOVESENSE_HR2,
            DeviceType.MOVESENSE_FLASH,
            DeviceType.CALLIBRI_ECG,
            *SYNCHRONI_ECG,
            *SHARED_EEG_MODELS,
            DeviceType.SYNTHETIC_HR,
            DeviceType.LIEF,
        ),
    ),
    InterfaceSpec(
        id="chest-hr",
        site="Chest (Strap)",
        modality="Heart Rate (BLE)",
        direction="measures",
        short_label="BLE Heart Rate",
        wave_kind="ppg",
        summary=(
            "Standard Bluetooth SIG 0x180D / 0x2A37 heart-rate and RR-interval notifications "
            "across generic chest straps."
        ),
        note="Feeds the Server Macro loop (Tier-2 macro control) and closed-loop HRV workspace.",
        views=("front",),
        front=MarkerPlacement(x=204, y=268, lx=32, ly=294, align="end"),
        catalog_devices=(
            DeviceType.GENERIC_BLE_HR,
            DeviceType.POLAR_VERITY,
            DeviceType.HEARTMATH,
        ),
    ),
    InterfaceSpec(
        id="chest-breath",
        site="Chest / Abdomen",
        modality="Respiration Belt",
        direction="measures",
        short_label="Breath Belt",
        wave_kind="breath",
        summary=(
            "Mechanical thoracic/abdominal expansion belt streamed directly over Chromium "
            "WebSerial into Worklet Slot 3 (Respiration)."
        ),
        note=(
            "Drives the Breath Pacer loop and 0.1 Hz resonance alignment without microphone pickup."
        ),
        views=("front",),
        front=MarkerPlacement(x=230, y=314, lx=32, ly=344, align="end"),
        catalog_devices=(DeviceType.SPIRE,),
        runtime_devices=(
            RuntimeDeviceEntry(
                name="Respiration Belt (Chromium WebSerial)",
                public_status="works_today",
                integration=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
                detail=(
                    "Browser WebSerial respiration stream implemented in sensor-bus.ts "
                    "(adapter_implemented_unqualified)."
                ),
            ),
        ),
    ),
    InterfaceSpec(
        id="wrist-emotibit",
        site="Wrist / Arm",
        modality="Skin Temp, EDA & PPG",
        direction="measures",
        short_label="Temp / EDA / PPG",
        wave_kind="eda",
        summary=(
            "The Shimmer3 GSR+ measures electrodermal activity (EDA) through finger "
            "electrodes. Existing EmotiBit recordings may include skin temperature, EDA, "
            "optical PPG and six-axis motion."
        ),
        note=(
            "EmotiBit playback remains available. Live connections are disabled pending a "
            "BrainFlow driver update. Only the original Shimmer3 GSR+ (hardware version 3) "
            "streams EDA through a local Bluetooth serial port. Shimmer3R is unsupported. "
            "Hardware qualification remains open."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=86, y=432, lx=32, ly=450, align="end"),
        back=MarkerPlacement(x=86, y=432, lx=32, ly=450, align="end"),
        catalog_devices=(
            DeviceType.EMOTIBIT,
            DeviceType.SHIMMER3_GSR_PLUS,
            DeviceType.GENERIC_BLE_PLX,
            DeviceType.GENERIC_BLE_THERMOMETER,
        ),
    ),
    InterfaceSpec(
        id="wrist-wearables",
        site="Wrist / Finger",
        modality="Sleep, HRV & Activity Wearables",
        direction="measures",
        short_label="Wearables (OAuth)",
        wave_kind="slow",
        summary=(
            "Compare sleep duration, resting HRV and daily activity over time. "
            "Available readings depend on the wearable and the permissions you grant."
        ),
        note=(
            "In the built-in web app, open Settings → Integrations and choose Google Health "
            "(Fitbit), Oura, WHOOP, Withings or Polar. Imports require operator setup and "
            "your permission. Saved readings cannot drive live feedback."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=374, y=430, lx=428, ly=450, align="start"),
        back=MarkerPlacement(x=374, y=430, lx=428, ly=450, align="start"),
        catalog_devices=(
            DeviceType.OURA_RING,
            DeviceType.WHOOP_BAND,
            DeviceType.FITBIT,
            DeviceType.GARMIN,
            DeviceType.SAMSUNG_HEALTH,
            DeviceType.HUAWEI_HEALTH,
            DeviceType.APPLE_WATCH,
            DeviceType.WITHINGS,
            DeviceType.EIGHTSLEEP,
            DeviceType.TERRA_UNIFIED,
        ),
    ),
    InterfaceSpec(
        id="surface-emg",
        site="Muscle surface (placement varies)",
        modality="Surface electromyography (sEMG)",
        direction="measures",
        short_label="Surface EMG",
        wave_kind="semg",
        summary=(
            "Surface electrodes record electrical activity from the muscle being observed. "
            "The upper arm is an example. Placement depends on the muscle and recording setup."
        ),
        note=(
            "Callibri EMG has a dedicated profile. Explore, FreeEEG, IronBCI32 and OpenBCI require "
            "an EMG input assignment in local BrainFlow. An EEG connection alone does not "
            "confirm a muscle signal. The gForcePro armband and gForceDual wristband are "
            "planned. Their Windows drivers supply raw counts without verified calibration."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=124, y=278, lx=32, ly=319, align="end"),
        back=MarkerPlacement(x=124, y=278, lx=32, ly=286, align="end"),
        catalog_devices=(
            DeviceType.CALLIBRI_EMG,
            DeviceType.GFORCE_PRO,
            DeviceType.GFORCE_DUAL,
            *SHARED_EEG_MODELS,
        ),
    ),
    InterfaceSpec(
        id="arm-glucose",
        site="Upper Arm",
        modality="Continuous Glucose (CGM)",
        direction="measures",
        short_label="Glucose (CGM)",
        wave_kind="slow",
        summary=(
            "Planned interstitial glucose context for slow-timescale metabolic correlation — "
            "strictly non-clinical."
        ),
        note=(
            "Not built yet. Never used for medical dosing, diabetes management, or clinical alarms."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=336, y=278, lx=428, ly=344, align="start"),
        back=MarkerPlacement(x=336, y=278, lx=428, ly=286, align="start"),
        catalog_devices=(DeviceType.DEXCOM, DeviceType.FREESTYLE_LIBRE),
    ),
    # ── OUTPUTS (5) ──
    InterfaceSpec(
        id="ears-audio",
        site="Ears (Bilateral)",
        modality="Dichotic & Binaural Audio",
        direction="acts",
        short_label="Dichotic Audio",
        wave_kind="binaural",
        summary=(
            "Primary dichotic stereo output (Channels 1–2): binaural, monaural, and "
            "isochronic carriers, seeded noise layers, and phase-locked acoustic actuation "
            "over headphones."
        ),
        note=(
            "Start at low volume. Binaural construction requires separate left and right "
            "headphone delivery."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=184, y=109, x2=276, y2=109, lx=32, ly=144, align="end"),
        back=MarkerPlacement(x=184, y=109, x2=276, y2=109, lx=32, ly=116, align="end"),
        runtime_devices=(
            RuntimeDeviceEntry(
                name="Stereo Headphones (Discrete Ch 1–2)",
                public_status="works_today",
                integration=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
                detail=(
                    "EBU R128 loudness and true-peak checked; isolated from somatic tactile "
                    "channels (never mixed into the headphone pair)."
                ),
            ),
            RuntimeDeviceEntry(
                name="Wired Low-Latency Audio Route",
                public_status="works_today",
                integration=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
                detail=(
                    "The acoustic loopback check requires less than 40 ms. Tier 1 also "
                    "checks that sensor transport plus audio output takes at most 40 ms "
                    "and refuses Bluetooth A2DP."
                ),
            ),
        ),
    ),
    InterfaceSpec(
        id="eyes-visual",
        site="Eyes (Visual Field)",
        modality="Visual Stimuli on Screen",
        direction="acts",
        short_label="Visual Stimuli",
        wave_kind="cymatics",
        summary=(
            "On-screen visual synthesis keeping categories strictly apart: three "
            "audio-derived signal views, eight labelled simulated cymatics figures, "
            "isoluminant field, and opt-in entrainment."
        ),
        note=(
            "All flashing rates are declared explicitly; static alternatives are first-class modes."
        ),
        views=("front",),
        front=MarkerPlacement(x=210, y=105, lx=32, ly=94, align="end"),
        runtime_devices=(
            RuntimeDeviceEntry(
                name=f"{len(FIGURE_NAMES)}-View Visual Vocabulary Renderer",
                public_status="works_today",
                integration=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
                detail=(
                    "Shared figure names across backend, renderer, and browser "
                    f"({', '.join(FIGURE_NAMES)}); brightness capped at "
                    f"{MAXIMUM_VISUAL_BRIGHTNESS:g}."
                ),
            ),
            RuntimeDeviceEntry(
                name="Opt-in Flashing Entrainment & Isoluminant Field",
                public_status="works_today",
                integration=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
                detail=(
                    "Gated behind per-open photosensitivity consent, automatically disabled "
                    "under prefers-reduced-motion, with a static alternative."
                ),
            ),
        ),
    ),
    InterfaceSpec(
        id="body-tactile",
        site="Torso / Admitted Body Sites",
        modality="Multichannel Tactile Stem",
        direction="acts",
        short_label="Tactile Stem (Ch 3–4)",
        wave_kind="tactile",
        summary=(
            "25–80 Hz somatic vibroacoustic transducers placed on session-screen-admitted "
            "body sites (anterior torso or paraspinal back), driven over disjoint discrete "
            "channels (Ch 3–4) or a secondary audio sink."
        ),
        note=(
            "Refuses activation unless all 4 somatic contraindication checks are confirmed "
            "(no pacemaker/ICD, no acute thrombosis, not pregnant, intact skin); mutes "
            "immediately on page hide."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=230, y=368, lx=428, ly=396, align="start"),
        back=MarkerPlacement(x=230, y=294, lx=428, ly=346, align="start"),
        runtime_devices=(
            RuntimeDeviceEntry(
                name="Discrete Multichannel Interface (4–8 ch · Ch 3–4)",
                public_status="works_today",
                integration=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
                detail=(
                    "Sample-clock-locked via DiscreteMultichannelHost; never mixes tactile "
                    "energy into Ch 1–2 headphones (hardware not qualified)."
                ),
            ),
            RuntimeDeviceEntry(
                name="Secondary AudioContext Sink (setSinkId)",
                public_status="works_today",
                integration=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
                detail=(
                    "Dedicated vibroacoustic transducer output device guarded by the "
                    "4-item per-session somatic contraindication screen."
                ),
            ),
        ),
    ),
    InterfaceSpec(
        id="hands-haptics",
        site="Hands (Palmar)",
        modality="DualSense & Joy-Con Haptics",
        direction="acts",
        short_label="WebHID Haptics",
        wave_kind="tactile",
        summary=(
            "High-definition voice-coil (Sony DualSense) and linear resonant actuator "
            "(Nintendo Joy-Con LRA) tactile pulses driven over Chromium WebHID."
        ),
        note=(
            "Withdrawing any somatic screening check immediately transmits neutral safe-zero "
            "and disconnects."
        ),
        views=("front", "back"),
        front=MarkerPlacement(x=76, y=486, x2=384, y2=486, lx=32, ly=510, align="end"),
        back=MarkerPlacement(x=76, y=486, x2=384, y2=486, lx=32, ly=510, align="end"),
        runtime_devices=(
            RuntimeDeviceEntry(
                name="DualSense Voice-Coil & Joy-Con LRA (WebHID)",
                public_status="works_today",
                integration=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
                detail=(
                    "Implemented in WebHidHapticsPanel.tsx with 4-item somatic screen, "
                    "hard -12 dBFS amplitude ceiling, and instant neutral safe-zero on "
                    "focus-loss, pause, or pagehide."
                ),
            ),
        ),
    ),
    InterfaceSpec(
        id="wrist-apollo",
        site="Wrist / Inner Forearm",
        modality="Apollo Neuro Haptics",
        direction="acts",
        short_label="Apollo Neuro",
        wave_kind="tactile",
        summary=(
            "Planned wrist/ankle wearable vibration band for gentle low-frequency somatic cues."
        ),
        note="Not built yet. Shown in the catalogue with honest not_integrated status.",
        views=("front", "back"),
        front=MarkerPlacement(x=104, y=392, lx=32, ly=396, align="end"),
        back=MarkerPlacement(x=104, y=392, lx=32, ly=396, align="end"),
        catalog_devices=(DeviceType.APOLLO_NEURO,),
    ),
)


LOOP_SPECS: tuple[LoopSpec, ...] = (
    LoopSpec(
        id="server-macro",
        name="Server Macro",
        badge="Tier 2 · Macro",
        source_id="chest-ecg",
        target_id="ears-audio",
        decision_x=422,
        decision_y=196,
        decision_title="SERVER MACRO",
        decision_sub="Tier-2 controller",
        gate="Routing: tier2_macro_control · Heart-rhythm beat adaptation",
        worklet_slot=None,
        worklet_mode="server_macro",
        routing_tier="tier2_macro_control",
        max_latency_ms=None,
        steps=(
            (
                "1 · MEASURE — FLUCTARA derives intervals from Polar H10 ECG at 130 Hz. "
                "Some BLE heart rate straps (0x180D) supply intervals directly. "
                "Both paths use fluctara.frame.v1."
            ),
            (
                "2 · DECIDE — Causal sensor projector evaluates frame quality annotations "
                "and computes a bounded macro beat-frequency adjustment without abrupt jumps."
            ),
            (
                "3 · ACT — Stereo headphone channels (Ch 1–2) smoothly ramp the dichotic "
                "beat frequency while keeping carrier loudness within EBU R128 bounds."
            ),
        ),
    ),
    LoopSpec(
        id="sws-plas",
        name="SWS PLAS",
        badge="Tier 1 · Slot 0",
        source_id="scalp-eeg",
        target_id="ears-audio",
        decision_x=12,
        decision_y=186,
        decision_title="WASM SLOT 0",
        decision_sub="sws_plas ≤ 40 ms",
        gate=(
            "Sensor to ear ≤ 40 ms · acoustic loopback < 40 ms when used · Bluetooth A2DP refused"
        ),
        worklet_slot=0,
        worklet_mode="sws_plas",
        routing_tier="tier1_sub_cycle_phase_lock",
        max_latency_ms=40,
        steps=(
            (
                "1 · MEASURE — The web app reads slow waves from scalp EEG in slot 0. Cues "
                "require at least 60 seconds of steady activity resembling sleep stage N2 or "
                "N3."
            ),
            (
                "2 · DECIDE — The audio processor predicts the phase at the ear. It requires a "
                "measured audio route and a combined sensor and audio delay of at most 40 ms. "
                "It refuses Bluetooth A2DP."
            ),
            (
                "3 · ACT — Pink-noise cues use 12 ms ramps to reduce clicks. Waking patterns, "
                "measured motion of at least 0.15 g from rest or unreadable input stop the "
                "cues."
            ),
        ),
    ),
    LoopSpec(
        id="theta-gamma",
        name="θ–γ PAC",
        badge="Tier 1 · Slot 1",
        source_id="scalp-eeg",
        target_id="ears-audio",
        decision_x=438,
        decision_y=196,
        decision_title="WASM SLOT 1",
        decision_sub="theta_gamma_pac",
        gate="Sensor to ear ≤ 40 ms · measured audio required · Bluetooth A2DP refused",
        worklet_slot=1,
        worklet_mode="theta_gamma_pac",
        routing_tier="tier1_sub_cycle_phase_lock",
        max_latency_ms=40,
        steps=(
            (
                "1 · MEASURE — Scalp EEG feeds instantaneous theta-band phase into "
                "SharedArrayBuffer Worklet Slot 1."
            ),
            (
                "2 · DECIDE — Real-time WASM estimator tracks theta phase quality and "
                "checks ControlTrustGate (admit, hold, or off) before unlocking modulation."
            ),
            (
                "3 · ACT — Ears (Ch 1–2) deliver theta-coupled gamma amplitude envelopes "
                "aligned to the predicted ear phase."
            ),
        ),
    ),
    LoopSpec(
        id="rsa-01hz",
        name="0.1 Hz RSA",
        badge="Slot 2 · Resonance",
        source_id="chest-ecg",
        target_id="body-tactile",
        secondary_target_id="ears-audio",
        decision_x=444,
        decision_y=326,
        decision_title="WASM SLOT 2",
        decision_sub="rsa_baroreflex",
        gate="Gate: Cardiac IBI quality check + somatic screen for Ch 3–4 tactile",
        worklet_slot=2,
        worklet_mode="rsa_baroreflex",
        routing_tier="tier1_sub_cycle_phase_lock",
        max_latency_ms=40,
        steps=(
            (
                "1 · MEASURE — FLUCTARA derives beat intervals from Polar H10 ECG. "
                "Worklet Slot 2 uses them to track respiratory sinus arrhythmia around 0.1 Hz."
            ),
            (
                "2 · DECIDE — rsa_baroreflex controller aligns pacing period to the user's "
                "calibration-passport resonance frequency and verifies the somatic safety screen."
            ),
            (
                "3 · ACT — Coordinated breath and resonance pacing acts simultaneously "
                "through Ears (Ch 1–2) and the disjoint multichannel tactile stem (Ch 3–4)."
            ),
        ),
    ),
    LoopSpec(
        id="breath-pacer",
        name="Breath Pacer",
        badge="Slot 3 · Pacing",
        source_id="chest-breath",
        target_id="eyes-visual",
        secondary_source_id="mouth-breath",
        decision_x=14,
        decision_y=186,
        decision_title="WASM SLOT 3",
        decision_sub="Breath tracker",
        gate="Gate: Local mic or WebSerial belt · static visual alternative supported",
        worklet_slot=3,
        worklet_mode="breath_pacer",
        routing_tier="tier2_macro_control",
        max_latency_ms=None,
        steps=(
            (
                "1 · MEASURE — WebSerial respiration belt (chest/abdomen) or local "
                "microphone acoustic breath detector (mouth/nose) streams breath phase "
                "into Slot 3."
            ),
            (
                "2 · DECIDE — Breath phase tracker smooths inhalation and exhalation "
                "transitions and checks reduced-motion and visual-safety settings."
            ),
            (
                "3 · ACT — Visual pacing cue renders on screen (with non-flashing static "
                "alternative) alongside optional gentle audio or haptic phase markers."
            ),
        ),
    ),
)


LIVE_SCENARIOS: Mapping[str, Mapping[str, object]] = {
    "rsa_active": {
        "active": ["chest-ecg", "chest-breath", "ears-audio", "body-tactile"],
        "refused": {},
        "simulated": [],
        "loop": "rsa-01hz",
        "bus": "Polar H10 (130 Hz) + WebSerial Belt · quality: normal",
        "worklet": "Slot 2 (rsa_baroreflex) · ControlTrustGate: ADMIT",
        "audio": "Discrete 4 ch · Ch 1–2 Headphones · Ch 3–4 Tactile",
        "tactile": "4/4 Somatic Screen OK · 40 Hz stem active",
        "classes": {
            "bus": "is-active",
            "worklet": "is-active",
            "audio": "is-active",
            "tactile": "is-active",
        },
    },
    "sws_active": {
        "active": ["scalp-eeg", "ears-audio"],
        "refused": {},
        "simulated": [],
        "loop": "sws-plas",
        "bus": "OpenBCI Cyton (250 Hz · 8 ch) · tier1_sub_cycle_phase_lock",
        "worklet": "Slot 0 (sws_plas) · sensor to ear 18.4 ms ≤ 40 ms · ADMIT",
        "audio": "Wired USB-DAC Ch 1–2 · Pink-noise bursts armed",
        "tactile": "Tactile stem idle (not requested by SWS PLAS)",
        "classes": {
            "bus": "is-active",
            "worklet": "is-active",
            "audio": "is-active",
            "tactile": "",
        },
    },
    "refusal": {
        "active": ["scalp-eeg"],
        "refused": {
            "ears-audio": (
                "REFUSED (bluetooth_a2dp_refused) · Tier 1 refuses Bluetooth A2DP "
                "regardless of latency. Try wired headphones and check the route again."
            ),
            "body-tactile": (
                "REFUSED (somatic_screen_incomplete): Multichannel tactile stem cannot start "
                "until all 4 per-session contraindication checks are confirmed."
            ),
            "hands-haptics": (
                "REFUSED (tactile_axis_disabled): Neutral safe-zero transmitted; WebHID "
                "haptics muted until tactile output preference and 4/4 screen are active."
            ),
        },
        "simulated": [],
        "loop": "sws-plas",
        "bus": "OpenBCI Ganglion (200 Hz) · streaming (upstream ready)",
        "worklet": "Slot 0 (sws_plas) · REFUSED · bluetooth_a2dp_refused · cues withheld",
        "audio": "Bluetooth A2DP detected · Tier-1 sub-cycle blocked",
        "tactile": "REFUSED: 4/4 somatic screen incomplete · safe-zero held",
        "classes": {
            "bus": "is-active",
            "worklet": "is-refused",
            "audio": "is-refused",
            "tactile": "is-refused",
        },
    },
    "sim_demo": {
        "active": ["ears-audio", "eyes-visual"],
        "refused": {},
        "simulated": ["scalp-eeg", "chest-ecg"],
        "loop": "server-macro",
        "bus": "Synthetic EEG + Synthetic HR · simulated: true",
        "worklet": "Server Macro Demo · SIMULATED (not physical physiology)",
        "audio": "Ch 1–2 Preview Stereo · 432 Hz / 10 Hz beat",
        "tactile": "Tactile & WebHID idle",
        "classes": {
            "bus": "is-sim",
            "worklet": "is-sim",
            "audio": "is-active",
            "tactile": "",
        },
    },
}


SILHOUETTE_PATH = (
    "M230 46C254 46 269 63 269 91C276 93 279 102 277 112"
    "C276 119 272 123 267 123C264 139 253 152 245 157L246 179"
    "C259 187 294 191 316 203C332 211 340 232 344 264"
    "C349 294 353 324 357 346C365 378 376 410 384 438"
    "C394 452 405 468 407 484C408 492 403 496 399 490"
    "C397 499 392 511 387 510C383 514 378 511 377 503"
    "C373 508 368 504 369 494C365 492 361 482 363 473"
    "C356 471 351 463 356 456C359 452 364 447 364 441"
    "C352 414 338 380 326 346C317 318 309 282 304 252"
    "C299 286 293 326 288 358C296 386 304 416 302 448"
    "C299 490 292 528 283 562C289 596 288 634 274 686"
    "C279 701 288 712 286 721C282 729 258 729 247 720"
    "C245 711 251 698 253 686C246 640 244 600 245 562"
    "C239 522 234 476 230 452C226 476 221 522 215 562"
    "C216 600 214 640 207 686C209 698 215 711 213 720"
    "C202 729 178 729 174 721C172 712 181 701 186 686"
    "C172 634 171 596 177 562C168 528 161 490 158 448"
    "C156 416 164 386 172 358C167 326 161 286 156 252"
    "C151 282 143 318 134 346C122 380 108 414 96 441"
    "C96 447 101 452 104 456C109 463 104 471 97 473"
    "C99 482 95 492 91 494C92 504 87 508 83 503"
    "C82 511 77 514 73 510C68 511 63 499 61 490"
    "C57 496 52 492 53 484C55 468 66 452 76 438"
    "C84 410 95 378 103 346C107 324 111 294 116 264"
    "C120 232 128 211 144 203C166 191 201 187 214 179L215 157"
    "C207 152 196 139 193 123C188 123 184 119 183 112"
    "C181 102 184 93 191 91C191 63 206 46 230 46Z"
)
