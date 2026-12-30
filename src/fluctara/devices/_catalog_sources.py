# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Product and protocol references for the device catalogue
"""Read-only access notes. Only the device catalogue can grant an adapter status."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AccessProfile:
    """Group models with common access conditions without grouping their capabilities."""

    title: str
    devices: tuple[str, ...]
    protocol: str
    account: str
    terms: str
    availability: str
    regions: str
    sources: tuple[tuple[str, str], ...]


_BOARD_GUIDE = "https://brainflow.readthedocs.io/en/stable/SupportedBoards.html"
BOARD_SOURCE = (
    "https://github.com/brainflow-dev/brainflow/blob/"
    "915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp"
)
_MUSE_TERMS = "https://choosemuse.com/pages/sdk-partners"
_LOCAL_ACCOUNT = "The local driver does not ask for a manufacturer login."
_BLUETOOTH_PERMISSION = "The browser needs permission to pair with the device."
_BLUETOOTH_TERMS = (
    "The service specification is public. Check Bluetooth qualification terms for a product."
)
_MUSE_LICENCE = "InteraXon requires a separate licence for commercial use of its SDK."
_SDK_TERMS = "The vendor publishes an SDK. Redistribution terms need separate review."

# Review the listed links and conditions together before advancing the date.
REVIEWED_ON = "2026-12-30"
PROFILES = (
    AccessProfile(
        title="OpenBCI Cyton and Daisy",
        devices=("openbci_cyton", "openbci_cyton_daisy"),
        protocol=(
            "The Cyton serial packet format covers eight inputs. Daisy expands this to "
            "sixteen by alternating packets. Use the USB radio dongle."
        ),
        account=_LOCAL_ACCOUNT,
        terms=(
            "OpenBCI publishes the packet format. Check the licence for each hardware "
            "design and driver."
        ),
        availability="OpenBCI lists both kits.",
        regions=(
            "The shop describes shipping to Europe. Confirm the destination and import charges."
        ),
        sources=(
            ("Cyton packet format", "https://docs.openbci.com/Cyton/CytonDataFormat/"),
            ("Cyton", "https://shop.openbci.com/products/cyton-biosensing-board-8-channel"),
            ("Daisy", "https://shop.openbci.com/products/cyton-daisy-biosensing-boards-16-channel"),
        ),
    ),
    AccessProfile(
        title="OpenBCI Ganglion",
        devices=("openbci_ganglion", "openbci_ganglion_native"),
        protocol=(
            "The published Bluetooth format carries compressed samples. Check the "
            "firmware and choose either the serial dongle or native Bluetooth."
        ),
        account=_LOCAL_ACCOUNT,
        terms=(
            "OpenBCI documents the commands and packet layouts. The browser requires "
            "Bluetooth permission."
        ),
        availability="The four-input board is listed separately from its dongle.",
        regions="OpenBCI publishes shipping conditions. Check the destination at checkout.",
        sources=(
            ("Packet format", "https://docs.openbci.com/Ganglion/GanglionDataFormat/"),
            ("Commands", "https://docs.openbci.com/Ganglion/GanglionSDK/"),
            ("Board", "https://shop.openbci.com/products/ganglion-board"),
        ),
    ),
    AccessProfile(
        title="NeuroPawn Knight",
        devices=("neuropawn_knight", "neuropawn_knight_imu"),
        protocol=(
            "The published USB serial formats differ. Match the packet length and "
            "motion firmware before choosing the model."
        ),
        account=_LOCAL_ACCOUNT,
        terms=(
            "The packet specification is public. Redistribution of firmware has separate terms."
        ),
        availability="The project documents both builds. Retail availability is unconfirmed.",
        regions="The board documentation does not establish shipping coverage.",
        sources=(
            ("Knight packets", "https://docs.neuropawn.tech/knight-board/data-format/"),
            ("Knight IMU", "https://docs.neuropawn.tech/knight-board/imu/"),
        ),
    ),
    AccessProfile(
        title="Mentalab Explore and Explore+",
        devices=(
            "mentalab_explore_4",
            "mentalab_explore_8",
            "mentalab_explore_plus_8",
            "mentalab_explore_plus_32",
        ),
        protocol=(
            "The local reader uses classic Bluetooth with legacy packets at 250 Hz. "
            "Check the input count. Newer Pro models use different formats."
        ),
        account="Pair the recorder locally. No Mentalab login is sent.",
        terms=(
            "Mentalab publishes Explorepy under the MIT licence. The firmware has separate terms."
        ),
        availability=(
            "Explore and Explore+ are earlier designs. Check the revision before ordering."
        ),
        regions="Confirm the original model and local supply with Mentalab.",
        sources=(
            ("Explorepy", "https://github.com/Mentalab-hub/explorepy"),
            ("Board support", _BOARD_GUIDE),
            ("Mentalab", "https://mentalab.com/about/"),
        ),
    ),
    AccessProfile(
        title="Muse 2",
        devices=("muse_2", "muse_2_bled"),
        protocol=(
            "The BrainFlow driver uses Bluetooth LE or a BLED112 dongle. Web Bluetooth "
            "applies to the native entry only."
        ),
        account=_LOCAL_ACCOUNT,
        terms=_MUSE_LICENCE,
        availability="Muse lists the four-channel headband.",
        regions=(
            "The shipping policy covers Canada, the US, the UK and most EU countries. "
            "Check model availability locally."
        ),
        sources=(
            ("Muse 2", "https://choosemuse.com/products/muse-2"),
            ("SDK terms", _MUSE_TERMS),
            ("Bluetooth support", _BOARD_GUIDE),
            ("Shipping policy", "https://choosemuse.com/policies/shipping-policy"),
        ),
    ),
    AccessProfile(
        title="Muse S, second generation",
        devices=("muse_s", "muse_s_bled"),
        protocol=(
            "Use the Gen 2 Bluetooth LE profile, with or without a BLED112. Athena uses "
            "a different layout. Its board 67 is for recordings only."
        ),
        account=_LOCAL_ACCOUNT,
        terms=_MUSE_LICENCE,
        availability=(
            "Muse describes Gen 2 and Athena separately. Current Gen 2 stock is uncertain."
        ),
        regions="The Canadian Gen 2 listing is a model reference. Check local availability.",
        sources=(
            ("Gen 2", "https://ca.choosemuse.com/pages/muse-s-gen2"),
            (
                "Model comparison",
                "https://choosemuse.com/blogs/news/athena-vs-muse-s-g2-the-biggest-brain-tech-upgrade-yet",
            ),
            ("SDK terms", _MUSE_TERMS),
        ),
    ),
    AccessProfile(
        title="Muse 2016",
        devices=("muse_2016", "muse_2016_bled"),
        protocol=(
            "The legacy BrainFlow profile carries EEG and motion over Bluetooth LE. The "
            "BLED112 version requires the dongle port."
        ),
        account=_LOCAL_ACCOUNT,
        terms=_MUSE_LICENCE,
        availability=("This is an earlier headband. Current retail availability is unconfirmed."),
        regions="The software profile does not establish regional stock.",
        sources=(
            ("Board support", _BOARD_GUIDE),
            ("Muse SDK", _MUSE_TERMS),
        ),
    ),
    AccessProfile(
        title="Enophone",
        devices=("enophone",),
        protocol=(
            "BrainFlow documents a paired Bluetooth headset. On Linux, specify the headset address."
        ),
        account=_LOCAL_ACCOUNT,
        terms=(
            "The adapter uses the documented BrainFlow interface. Vendor redistribution "
            "rights remain unconfirmed."
        ),
        availability=(
            "This profile covers the original headset. New hardware revisions "
            "require a separate check."
        ),
        regions="No country list was verified for the original headset.",
        sources=(
            ("Enophone", "https://www.eno.fm/"),
            ("Board support", _BOARD_GUIDE),
        ),
    ),
    AccessProfile(
        title="PiEEG",
        devices=("pieeg",),
        protocol=(
            "The Raspberry Pi shield has a BrainFlow profile. Its signed EEG values "
            "cannot be recovered reliably in the reviewed driver."
        ),
        account="There is no capture or playback route to sign into.",
        terms=(
            "The store describes the hardware. Publication of a board ID does not grant "
            "driver rights."
        ),
        availability="PiEEG lists its eight-input shield.",
        regions="The shop lists a US dollar price. Delivery depends on the destination.",
        sources=(
            ("PiEEG-8", "https://www.pieeg.com/store/pieeg"),
            ("Board support", _BOARD_GUIDE),
        ),
    ),
    AccessProfile(
        title="ANT Neuro eego",
        devices=(
            "ant_neuro_ee_410",
            "ant_neuro_ee_411",
            "ant_neuro_ee_430",
            "ant_neuro_ee_211",
            "ant_neuro_ee_212",
            "ant_neuro_ee_213",
            "ant_neuro_ee_214",
            "ant_neuro_ee_215",
            "ant_neuro_ee_221",
            "ant_neuro_ee_222",
            "ant_neuro_ee_223",
            "ant_neuro_ee_224",
            "ant_neuro_ee_225",
            "ant_neuro_ee_511",
        ),
        protocol=(
            "The vendor SDK reports both impedance and voltage. Reused rows make a file "
            "ambiguous without the measurement mode."
        ),
        account=(
            "There is no active connection. Access to the vendor SDK needs separate confirmation."
        ),
        terms="Check the SDK licence with ANT Neuro before integrating or distributing it.",
        availability=(
            "The manufacturer lists the eego family. Confirm the exact EE model and revision."
        ),
        regions="Ask the regional supplier which amplifier and SDK package it provides.",
        sources=(
            ("eego systems", "https://www.ant-neuro.com/products/eeg-solutions"),
            ("BrainFlow models", BOARD_SOURCE),
        ),
    ),
    AccessProfile(
        title="Neurosity Crown",
        devices=("neurosity_crown",),
        protocol=(
            "The local driver listens on the same network as the headset. This path "
            "does not use the Neurosity SDK."
        ),
        account=(
            "FLUCTARA does not collect a Neurosity login. Device setup may still require one."
        ),
        terms="Check the vendor SDK terms separately if using it for setup or other apps.",
        availability="Neurosity documents the Crown. Retail stock is unconfirmed.",
        regions="Check the regional store and local network requirements.",
        sources=(
            ("Crown", "https://neurosity.co/crown"),
            ("Neurosity SDK", "https://docs.neurosity.co/docs/overview/"),
            ("Board support", _BOARD_GUIDE),
        ),
    ),
    AccessProfile(
        title="Unicorn Hybrid Black",
        devices=("unicorn_hybrid_black",),
        protocol="BrainFlow uses the vendor library to open a paired Bluetooth headset.",
        account=(
            "Pair the headset locally. The vendor associates software keys with the purchase email."
        ),
        terms="Confirm which software licence accompanies the headset before transferring it.",
        availability="g.tec lists the eight-channel headset.",
        regions="Confirm country support and licence delivery with the seller.",
        sources=(
            (
                "Unicorn and licensing",
                "https://www.gtec.at/product/unicorn-hybrid-black-bci-platform/",
            ),
            ("Board support", _BOARD_GUIDE),
        ),
    ),
    AccessProfile(
        title="BrainBit Headband",
        devices=("brainbit", "brainbit_bled"),
        protocol=(
            "The original headband uses four EEG channels. Choose native Bluetooth on "
            "Windows or macOS, or the BLED112 serial path."
        ),
        account=_LOCAL_ACCOUNT,
        terms=_SDK_TERMS,
        availability=(
            "The vendor lists the original headband. Other BrainBit models have different profiles."
        ),
        regions=("The European shop lists the headband. Verify delivery to the intended country."),
        sources=(
            ("Headband", "https://brainbit.com/hardware-solutions/brainbit-headband/"),
            ("Electrode placement", "https://sdk.brainbit.com/device-recommendation/"),
            (
                "European store",
                "https://store.brainbit.com/en-nl/collections/hardware/products/brainbit-sdk",
            ),
        ),
    ),
    AccessProfile(
        title="Callibri Yellow",
        devices=("callibri_eeg", "callibri_emg", "callibri_ecg"),
        protocol=(
            "Select a single Bluetooth mode for each sensor. EEG, EMG and ECG use "
            "different rates on the same Yellow model."
        ),
        account=_LOCAL_ACCOUNT,
        terms=_SDK_TERMS,
        availability=("BrainBit lists Callibri sensors as a family. Confirm the colour and mode."),
        regions="The European shop lists the family. Verify local supply for Yellow.",
        sources=(
            ("Callibri", "https://brainbit.com/hardware-solutions/callibri-sensors/"),
            ("SDK", "https://sdk.brainbit.com/sdk2_overview/"),
            (
                "European store",
                "https://store.brainbit.com/en-nl/collections/hardware/products/callibri-sdk",
            ),
        ),
    ),
    AccessProfile(
        title="FreeEEG",
        devices=("freeeeg32", "freeeeg128"),
        protocol=(
            "The boards use different serial packet layouts. Match the number of inputs "
            "and serial port to the design."
        ),
        account=_LOCAL_ACCOUNT,
        terms=(
            "The project publishes its files under AGPL-3.0. Check third-party parts separately."
        ),
        availability=("The projects publish a 32-input beta design and a 128-input alpha design."),
        regions="Project files are public. Assembly and shipping depend on the supplier.",
        sources=(
            ("FreeEEG32", "https://github.com/neuroidss/FreeEEG32-beta"),
            ("FreeEEG128", "https://github.com/neuroidss/FreeEEG128-alpha"),
            ("Board support", _BOARD_GUIDE),
        ),
    ),
    AccessProfile(
        title="IronBCI-32",
        devices=("ironbci_32",),
        protocol=(
            "The BrainFlow serial profile reads 32 inputs at 512 Hz. Check the port and "
            "electrode assignments."
        ),
        account=_LOCAL_ACCOUNT,
        terms="Consult the hardware supplier for the terms of any bundled software.",
        availability="PiEEG lists IronBCI-32 separately from its Raspberry Pi shield.",
        regions="The shop displays a US dollar price. Check shipping at checkout.",
        sources=(
            ("IronBCI-32", "https://www.pieeg.com/store/ironbci-32"),
            ("Board support", _BOARD_GUIDE),
        ),
    ),
    AccessProfile(
        title="Shimmer3 GSR+",
        devices=("shimmer3_gsr_plus",),
        protocol=(
            "Select the paired Bluetooth serial port. Only the original Shimmer3 "
            "hardware version 3 provides the supported conductance channel."
        ),
        account=_LOCAL_ACCOUNT,
        terms="The firmware project and commercial desktop tools have separate terms.",
        availability=("Shimmer lists the newer Shimmer3R. The local driver rejects that revision."),
        regions="Check local availability of the original unit before choosing this profile.",
        sources=(
            ("Original firmware", "https://github.com/ShimmerResearch/shimmer3-firmware"),
            ("Newer Shimmer3R", "https://www.shimmersensing.com/product/shimmer3-gsr-unit/"),
            ("Board support", _BOARD_GUIDE),
        ),
    ),
    AccessProfile(
        title="EmotiBit",
        devices=("emotibit",),
        protocol=(
            "The audited reader handles recordings from board 47. Live Wi-Fi input "
            "remains disabled."
        ),
        account=(
            "Reading a local file uses FLUCTARA consent. The reader does not request a "
            "vendor login."
        ),
        terms="Check the licence of the firmware and capture software separately.",
        availability=(
            "The vendor lists the wearable. A current listing does not change the file format."
        ),
        regions="The manufacturer does not confirm a country list on the cited page.",
        sources=(
            ("EmotiBit", "https://www.emotibit.com/"),
            ("Recording layout", BOARD_SOURCE),
        ),
    ),
    AccessProfile(
        title="OYMotion gForce",
        devices=("gforce_pro", "gforce_dual"),
        protocol=(
            "The Windows interface reports raw EMG counts. Conversion to physical units "
            "is unresolved. Dual packet handling also needs verification."
        ),
        account="There is no active route. Check vendor requirements for driver access.",
        terms="The SDK and Windows drivers need a separate licence review.",
        availability="OYMotion documents the Pro armband and Dual wristband separately.",
        regions="Confirm regional model numbers and driver availability.",
        sources=(
            ("gForcePro", "https://developer.oymotion.com/gForcePro/gForcePro/"),
            ("gForceDual", "https://www.oymotion.com/en/product51/171"),
            ("Board support", _BOARD_GUIDE),
        ),
    ),
    AccessProfile(
        title="Synchroni and OB recorders",
        devices=(
            "synchroni_trio",
            "synchroni_octo",
            "ob5000max",
            "synchroni_neo",
            "synchroni_uno",
            "ob3000",
        ),
        protocol=(
            "Use the original board ID and default BrainFlow recording layout. Timing "
            "and missing-sample flags cannot be reconstructed from these files."
        ),
        account=(
            "Local file replay requires FLUCTARA consent. No vendor account is passed to "
            "the reader."
        ),
        terms=(
            "The public SDK repository does not establish rights to distribute the vendor drivers."
        ),
        availability=(
            "The SDK and board descriptors identify six recording layouts. Retail "
            "status is unconfirmed."
        ),
        regions="File format support is independent of hardware distribution.",
        sources=(
            ("Synchroni SDK", "https://github.com/oymotion/SynchroniSDKPython"),
            ("Recording layouts", BOARD_SOURCE),
        ),
    ),
    AccessProfile(
        title="EMOTIV EPOC X and Insight",
        devices=("emotiv_epoc_x", "emotiv_insight"),
        protocol=(
            "Cortex provides a local API through the vendor software. Available data "
            "streams depend on the headset and developer licence."
        ),
        account="EMOTIV requires an EmotivID and application credentials.",
        terms=(
            "Check the licence for the intended data stream. Do not assume that raw EEG is "
            "included."
        ),
        availability="EMOTIV lists EPOC X and Insight as separate products.",
        regions="Check local product availability and the software offer for the region.",
        sources=(
            ("Cortex API", "https://emotiv.gitbook.io/cortex-api"),
            ("EPOC X", "https://www.emotiv.com/epoc-x"),
            ("Insight", "https://www.emotiv.com/insight"),
        ),
    ),
    AccessProfile(
        title="FocusCalm",
        devices=("focuscalm",),
        protocol="No supported raw signal protocol was identified for this headband.",
        account="There is no FLUCTARA login path. Current app access is unconfirmed.",
        terms="No developer or redistribution rights were verified.",
        availability=(
            "The online store reported temporary unavailability during review. "
            "Product status remains uncertain."
        ),
        regions="Regional availability could not be confirmed.",
        sources=(
            ("FocusCalm", "https://focuscalm.com/"),
            ("Support", "https://focuscalm.com/pages/support"),
        ),
    ),
    AccessProfile(
        title="Mendi",
        devices=("mendi_fnirs",),
        protocol=(
            "The mobile app pairs with the headset. No public acquisition protocol was "
            "verified for the optical signal."
        ),
        account=(
            "FLUCTARA does not connect to a Mendi account. Confirm app setup with the vendor."
        ),
        terms=(
            "Mendi includes its core app features with purchase. That offer does not "
            "include a documented raw feed."
        ),
        availability="Mendi lists the headset.",
        regions=("The delivery list includes Australia, Canada and selected European countries."),
        sources=(
            ("Headset", "https://www.mendi.io/products/mendi"),
            (
                "App access",
                "https://help.mendi.io/hc/en-gb/articles/23409381176220-Does-Mendi-have-a-subscription",
            ),
            (
                "Delivery",
                "https://help.mendi.io/hc/en-gb/articles/23409197704476-Where-Do-You-Deliver-To",
            ),
        ),
    ),
    AccessProfile(
        title="Synthetic sources",
        devices=("synthetic_eeg", "synthetic_hr"),
        protocol=(
            "FLUCTARA generates the samples in software. There is no physical sensor or "
            "Bluetooth protocol."
        ),
        account="No device account is involved.",
        terms="Use generated samples for testing. They do not establish hardware performance.",
        availability="Included with the server.",
        regions="No physical product or shipping region applies.",
        sources=(
            ("FLUCTARA device guide", "https://fluctara.com/manual/latest/userguide/devices/"),
        ),
    ),
    AccessProfile(
        title="Heart rate over Bluetooth",
        devices=("generic_ble_hr",),
        protocol=(
            "The Bluetooth SIG Heart Rate Service uses service 0x180D. Beat intervals are optional."
        ),
        account=_BLUETOOTH_PERMISSION,
        terms=_BLUETOOTH_TERMS,
        availability=(
            "A standard service identifies a format. Check the exact sensor and firmware."
        ),
        regions="The service has no regional store. Hardware supply varies by model.",
        sources=(
            (
                "Heart Rate Service",
                "https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/HRS_v1.0/out/en/index-en.html",
            ),
        ),
    ),
    AccessProfile(
        title="Pulse oximetry over Bluetooth",
        devices=("generic_ble_plx",),
        protocol=(
            "The Bluetooth SIG Pulse Oximeter Service uses service 0x1822. Confirm "
            "which measurement characteristics the device exposes."
        ),
        account=_BLUETOOTH_PERMISSION,
        terms=_BLUETOOTH_TERMS,
        availability="A standard profile does not identify a particular oximeter.",
        regions="Check the exact regional model and firmware.",
        sources=(
            (
                "Pulse Oximeter Service",
                "https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/PLXS_v1.0.1/out/en/index-en.html",
            ),
        ),
    ),
    AccessProfile(
        title="Temperature over Bluetooth",
        devices=("generic_ble_thermometer",),
        protocol=(
            "The Bluetooth SIG Health Thermometer Service uses service 0x1809. A "
            "proprietary thermometer may use other services."
        ),
        account=_BLUETOOTH_PERMISSION,
        terms=_BLUETOOTH_TERMS,
        availability="This entry describes a service. Check the actual thermometer.",
        regions="Check the exact regional model and firmware.",
        sources=(
            (
                "Health Thermometer Service",
                "https://www.bluetooth.com/specifications/specs/health-thermometer-service-1-0/",
            ),
        ),
    ),
    AccessProfile(
        title="Lab Streaming Layer",
        devices=("lsl_stream",),
        protocol=(
            "A local inlet subscribes to a named stream or stream type. The upstream "
            "sender determines the channels, units and timing."
        ),
        account="No LSL login is required. The sending application may require one.",
        terms=(
            "The liblsl licence covers the library. Obtain permission to receive the source data."
        ),
        availability=(
            "The project maintains the streaming library independently of hardware vendors."
        ),
        regions="The stream must be reachable on the local network.",
        sources=(
            ("LSL overview", "https://labstreaminglayer.readthedocs.io/info/intro.html"),
            ("liblsl licence", "https://github.com/sccn/liblsl/blob/dev/LICENSE"),
        ),
    ),
    AccessProfile(
        title="Polar H10 and Verity Sense",
        devices=("polar_h10", "polar_verity"),
        protocol=(
            "Use Web Bluetooth for the Polar sensor stream. AccessLink imports saved "
            "Polar Flow records separately from live data."
        ),
        account=(
            "Bluetooth needs local permission. Sync requires a Polar Flow account, an "
            "operator application and OAuth consent."
        ),
        terms="Review the BLE SDK licence separately from the AccessLink developer terms.",
        availability="Polar lists both the chest strap and the optical sensor.",
        regions=(
            "The global catalogue lists both models. Check local sales and Flow service access."
        ),
        sources=(
            ("H10", "https://www.polar.com/en/sensors/h10-heart-rate-sensor"),
            ("Verity Sense", "https://www.polar.com/en/products/accessories/polar-verity-sense"),
            (
                "BLE licence",
                "https://github.com/polarofficial/polar-ble-sdk/blob/master/Polar_SDK_License.txt",
            ),
            ("AccessLink", "https://www.polar.com/accesslink-api/"),
        ),
    ),
    AccessProfile(
        title="Movesense HR2 and Flash",
        devices=("movesense_hr2", "movesense_flash"),
        protocol=(
            "The published GATT SensorData Protocol exposes measurements over Bluetooth "
            "LE. The standard Bluetooth Heart Rate Service listed for HR2 is a separate "
            "interface. Check the installed firmware. This excludes the MD model."
        ),
        account=(
            "The Python decoder needs no vendor account. FLUCTARA has no browser pairing "
            "control for the Movesense GATT SensorData Protocol."
        ),
        terms=(
            "Movesense lists evaluation terms and a separate commercial licence. "
            "Confirm which terms cover the firmware and intended use."
        ),
        availability=(
            "The vendor lists HR2 and Flash variants. Confirm GATT support on the exact unit."
        ),
        regions="Check distributor coverage for the hardware revision.",
        sources=(
            ("HR2", "https://www.movesense.com/product/movesense-sensor-hr2/"),
            ("Flash", "https://www.movesense.com/product/movesense-flash/"),
            ("GATT protocol", "https://www.movesense.com/docs/esw/gatt_sensordata_protocol/"),
            ("Terms and evaluation licence", "https://www.movesense.com/terms/"),
            ("Developer FAQ", "https://www.movesense.com/faq/"),
            ("Model list", "https://www.movesense.com/shop/"),
        ),
    ),
    AccessProfile(
        title="Oura Ring",
        devices=("oura_ring",),
        protocol=(
            "The Oura v2 API supplies saved measurements. The ring does not stream live "
            "data through this connection."
        ),
        account="Use an Oura account and consent to an operator-registered OAuth application.",
        terms=(
            "Oura limits new applications to ten users until approval. Account "
            "entitlements affect access."
        ),
        availability="Oura lists its rings and maintains the API.",
        regions=(
            "Oura lists supported countries and distinguishes direct sales from local "
            "retailers. Check the billing country for membership."
        ),
        sources=(
            ("Oura", "https://ouraring.com/"),
            ("API and user limits", "https://cloud.ouraring.com/docs"),
            ("Authentication", "https://cloud.ouraring.com/docs/authentication"),
            (
                "Supported countries",
                "https://support.ouraring.com/hc/en-us/articles/41056787356307-Supported-Countries",
            ),
        ),
    ),
    AccessProfile(
        title="WHOOP",
        devices=("whoop_band",),
        protocol=(
            "The WHOOP v2 API imports saved records through OAuth. It does not provide "
            "the browser with a live sensor feed."
        ),
        account=("Members authorise a registered app. A developer also needs a WHOOP membership."),
        terms="WHOOP reviews applications before public release.",
        availability="WHOOP offers the service with a membership.",
        regions=(
            "The delivery directory lists Canada and the EU. Check membership "
            "eligibility separately."
        ),
        sources=(
            ("Membership", "https://www.whoop.com/"),
            ("Developer access", "https://developer.whoop.com/docs/developing/overview/"),
            ("OAuth", "https://developer.whoop.com/docs/developing/oauth/"),
            ("Shipping", "https://support.whoop.com/s/article/Where-does-WHOOP-ship-to"),
        ),
    ),
    AccessProfile(
        title="Fitbit and Google Health",
        devices=("fitbit",),
        protocol=(
            "The Google Health API imports saved Fitbit data. The earlier Fitbit Web "
            "API has retired."
        ),
        account=(
            "Use a Google account and grant new Google OAuth consent. Earlier Fitbit "
            "permissions do not carry over."
        ),
        terms=("Google Health permissions and the user data policy apply to each requested scope."),
        availability=(
            "Google lists Fitbit devices. Legacy Fitbit authorisation ended on 2 November 2026."
        ),
        regions=(
            "The US store lists devices. Confirm Google Health access for the account country."
        ),
        sources=(
            ("Fitbit devices", "https://store.google.com/us/category/watches_trackers"),
            ("Migration", "https://developers.google.com/health/migration"),
            (
                "User data policy",
                "https://developers.google.com/health/policies/health-api-developer-user-data-policy",
            ),
        ),
    ),
    AccessProfile(
        title="Withings",
        devices=("withings",),
        protocol="The Withings web API imports saved measurements after OAuth authorisation.",
        account="Use a Withings account and grant access to the registered application.",
        terms=(
            "The developer must register a callback and request only the scopes required "
            "for the import."
        ),
        availability="Withings maintains the API for connected products.",
        regions="Check product availability and service support in the local Withings store.",
        sources=(
            ("Products", "https://www.withings.com/"),
            (
                "OAuth",
                "https://developer.withings.com/developer-guide/v3/integration-guide/public-health-data-api/get-access/oauth-web-flow/",
            ),
            ("Data services", "https://developer.withings.com/api-reference/"),
        ),
    ),
    AccessProfile(
        title="Garmin Connect",
        devices=("garmin",),
        protocol=(
            "The Health API provides records after a device syncs to Garmin Connect. An "
            "API listing does not enable a FLUCTARA connection."
        ),
        account=("A user grants consent in Garmin Connect. The operator needs programme access."),
        terms=(
            "Garmin reviews programme applications. Confirm the commercial agreement before use."
        ),
        availability="Garmin publishes its Health API as an enterprise service.",
        regions="Verify access for the intended business and country.",
        sources=(
            (
                "Health API",
                "https://developer.garmin.com/gc-developer-program/enterprise/health-api/",
            ),
            ("UK devices", "https://www.garmin.com/en-GB/c/wearables-smartwatches/"),
        ),
    ),
    AccessProfile(
        title="Samsung Health",
        devices=("samsung_health",),
        protocol=(
            "The Samsung Health Data SDK reads selected records through an Android "
            "companion. It does not expose a direct watch connection here."
        ),
        account=(
            "The user grants permissions in Samsung Health. No companion sign-in is "
            "available in FLUCTARA."
        ),
        terms="Samsung requests partner registration before app distribution.",
        availability="Samsung publishes a mobile application and a separate data SDK.",
        regions=(
            "Samsung lists the app in the US and UK. Check device and country support "
            "for each data type."
        ),
        sources=(
            ("Data SDK", "https://developer.samsung.com/health/data/process.html"),
            ("US app", "https://www.samsung.com/us/apps/samsung-health/"),
            ("UK app", "https://www.samsung.com/uk/apps/samsung-health/"),
        ),
    ),
    AccessProfile(
        title="HUAWEI Health",
        devices=("huawei_health",),
        protocol=(
            "Health Kit provides controlled access to health data. The handset app is "
            "separate from the developer interface."
        ),
        account=(
            "A developer must apply for Health Kit access. Users authorise access to their records."
        ),
        terms="The Health Kit agreement and approved data permissions govern an application.",
        availability="Huawei publishes the service and a permission application process.",
        regions="Confirm regional Health Kit availability for the registered application.",
        sources=(
            ("Health app", "https://consumer.huawei.com/en/mobileservices/health/"),
            (
                "Health Kit permissions",
                "https://developer.huawei.com/consumer/en/doc/hms-guides/apply_kitservice-0000001050071707/",
            ),
        ),
    ),
    AccessProfile(
        title="Apple Watch",
        devices=("apple_watch",),
        protocol=(
            "HealthKit provides an app interface for selected records on Apple devices. "
            "Pairing a watch does not grant access to its data."
        ),
        account=(
            "An iPhone or watch app must request permission for each data type. A "
            "website cannot request those permissions directly."
        ),
        terms=("Apple requires HealthKit entitlements and usage descriptions for the native app."),
        availability=("Apple lists its watches. FLUCTARA has no HealthKit companion connection."),
        regions=(
            "Features vary by country and watch model. Verify the feature in the local catalogue."
        ),
        sources=(
            ("Apple Watch", "https://www.apple.com/watch/"),
            (
                "HealthKit permissions",
                "https://developer.apple.com/documentation/healthkit/authorizing-access-to-health-data",
            ),
            ("Developer guide", "https://developer.apple.com/health-fitness/"),
        ),
    ),
    AccessProfile(
        title="Eight Sleep",
        devices=("eightsleep",),
        protocol=(
            "The Pod works with the vendor app. No supported interface for third-party "
            "acquisition was verified."
        ),
        account=(
            "Check the Pod account and membership requirements with Eight Sleep. There "
            "is no FLUCTARA login path."
        ),
        terms="App access does not establish data export or integration rights.",
        availability="The manufacturer lists its Pod family.",
        regions="The European shop lists the Pod. Confirm delivery for the destination.",
        sources=(
            ("Pod", "https://www.eightsleep.com/"),
            ("European shop", "https://www.eightsleep.com/eu/bed-cooling-hsa/"),
        ),
    ),
    AccessProfile(
        title="Terra",
        devices=("terra_unified",),
        protocol=(
            "The intermediary platform connects provider accounts through a developer "
            "project. It is not a sensor protocol."
        ),
        account=(
            "The operator needs a Terra project and provider access. The account holder "
            "must agree to share data."
        ),
        terms="Check the Terra service agreement and each provider's terms separately.",
        availability="Terra offers a commercial integration service.",
        regions="Provider availability depends on the service, account and region.",
        sources=(
            ("Platform", "https://tryterra.co/"),
            ("Developer setup", "https://docs.tryterra.co/introduction/account-setup-and-api-keys"),
            ("Service terms", "https://tryterra.co/terms-of-service"),
        ),
    ),
    AccessProfile(
        title="HeartMath",
        devices=("heartmath",),
        protocol=(
            "The Inner Balance app uses Bluetooth. No matching public acquisition "
            "profile has been verified for this entry."
        ),
        account=(
            "Use the vendor's pairing instructions for its app. FLUCTARA does not "
            "request a HeartMath account."
        ),
        terms=(
            "App licensing does not establish permission to redistribute the Bluetooth protocol."
        ),
        availability=(
            "HeartMath lists Inner Balance products. Confirm which generation is in use."
        ),
        regions="The product page does not confirm support for all regional variants.",
        sources=(
            ("Inner Balance", "https://www.heartmath.com/products/"),
            ("Bluetooth and app", "https://kb.heartmath.com/en/inner-balance/inner-balance-faq"),
        ),
    ),
    AccessProfile(
        title="Spire",
        devices=("spire",),
        protocol=(
            "Wellinks describes the Spire monitoring service. No independent data "
            "protocol was verified for the sensor."
        ),
        account=(
            "Access follows the provider's service arrangements. FLUCTARA has no enrolment path."
        ),
        terms=(
            "Check the provider agreement for data access. The product page is not a "
            "developer licence."
        ),
        availability=("Wellinks lists the service. A standalone retail sensor was not confirmed."),
        regions="Check eligibility and service area with the provider.",
        sources=(
            ("Spire", "https://www.wellinks.com/spire"),
            ("Service terms", "https://www.wellinks.com/legal/terms-of-services"),
        ),
    ),
    AccessProfile(
        title="Lief",
        devices=("lief",),
        protocol=(
            "The wearable works with its app. No public data acquisition protocol was verified."
        ),
        account=(
            "Check current app and account requirements with Lief. FLUCTARA offers no Lief sign-in."
        ),
        terms="A wearable purchase does not establish access to its data interface.",
        availability="Lief lists a wearable subscription. Check which service is included.",
        regions="Check the delivery destination at checkout.",
        sources=(
            ("Lief", "https://lief.ai/"),
            ("Store", "https://buy.lief.ai/"),
        ),
    ),
    AccessProfile(
        title="Apollo Neuro",
        devices=("apollo_neuro",),
        protocol=(
            "The vendor app controls the wearable. No FLUCTARA output protocol has been "
            "implemented."
        ),
        account=(
            "The app manages device settings and membership. FLUCTARA does not request "
            "an Apollo login."
        ),
        terms="A subscription does not confer developer access to output controls.",
        availability="Apollo lists the wearable and separate app features.",
        regions=(
            "Apollo publishes regional delivery information. Check current destination eligibility."
        ),
        sources=(
            ("Wearable and shipping", "https://apolloneuro.com/"),
            (
                "Support",
                "https://help.apolloneuro.com/hc/en-us/articles/39481416733847-Frequently-Asked-Questions",
            ),
        ),
    ),
    AccessProfile(
        title="Dexcom",
        devices=("dexcom",),
        protocol=(
            "The developer service documents a v3 API. The test environment does not "
            "provide a connection to a user's sensor."
        ),
        account=(
            "An operator must register a developer application. Real data requires "
            "separate authorisation."
        ),
        terms=("Review production access with Dexcom before requesting any account permissions."),
        availability=(
            "Dexcom publishes developer documentation separately from its sensor catalogue."
        ),
        regions=(
            "Confirm API eligibility and the account region independently of sensor availability."
        ),
        sources=(
            ("Developer registration", "https://developer.dexcom.com/docs/dexcom/getting-started/"),
            ("Regional products", "https://www.dexcom.com/"),
        ),
    ),
    AccessProfile(
        title="FreeStyle Libre",
        devices=("freestyle_libre",),
        protocol=(
            "LibreLinkUp lets invited people view shared readings. It is not a "
            "documented FLUCTARA import route."
        ),
        account=(
            "The recipient signs into LibreLinkUp and accepts an invitation. Do not "
            "enter those credentials in FLUCTARA."
        ),
        terms="Permission to view shared records does not grant application access.",
        availability="Abbott lists the sensors and the companion service separately.",
        regions=(
            "The LibreLinkUp list includes Canada and Switzerland. Check both the app "
            "country and sensor version."
        ),
        sources=(
            ("LibreLinkUp regions", "https://www.librelinkup.com/"),
            ("Sharing guide", "https://www.librelinkup.com/articles/getting-started"),
            ("Products", "https://www.freestyle.abbott/"),
        ),
    ),
)
