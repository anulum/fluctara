# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Cited Sources
"""Primary sources that bench thresholds cite.

Every entry was read in the primary document on 2026-12-04 and quotes it
verbatim. A bench threshold must name one of these sources; a check whose
limit has no primary source stays measured only and cannot pass.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class CitedSource:
    """One primary document a bench threshold relies on.

    Attributes
    ----------
    source_id : str
        Stable identifier thresholds cite.
    title : str
        Document title.
    document : str
        Publisher, document number and revision or commit.
    locator : str
        Section, table, page or line of the cited statement.
    url : str
        Where the document was read.
    quote : str
        The cited statement, verbatim.
    """

    source_id: str
    title: str
    document: str
    locator: str
    url: str
    quote: str


_ADS1299_TITLE = (
    "ADS1299 Low-Noise, 8-Channel, 24-Bit Analog-to-Digital Converter for Biopotential Measurements"
)
_ADS1299_DOCUMENT = "Texas Instruments SBAS499C (July 2012, revised January 2017)"
_ADS1299_URL = "https://www.ti.com/lit/ds/symlink/ads1299.pdf"
_OPENBCI_DOCS = "OpenBCI Documentation, commit 6f54809027e9"
_OPENBCI_BLOB = "https://github.com/OpenBCI/Documentation/blob/6f54809027e9/website/docs/"

SOURCES: MappingProxyType[str, CitedSource] = MappingProxyType(
    {
        source.source_id: source
        for source in (
            CitedSource(
                source_id="knight.sample_rate",
                title="NeuroPawn Knight and Knight IMU default preset",
                document="BrainFlow 5.24.0, retrieved 2026-12-25",
                locator="brainflow_boards.cpp, lines 1053 and 1161",
                url="https://github.com/brainflow-dev/brainflow/blob/"
                "915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/"
                "brainflow_boards.cpp#L1053-L1161",
                quote='{"sampling_rate", 125}',
            ),
            *(
                CitedSource(
                    source_id=f"mentalab.{preset}.sample_rate",
                    title=f"Mentalab Explore and Explore+ {preset} preset",
                    document="BrainFlow 5.24.0, retrieved 2026-12-24",
                    locator=f"brainflow_boards.cpp, lines {lines}",
                    url="https://github.com/brainflow-dev/brainflow/blob/"
                    "915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/"
                    "brainflow_boards.cpp#L781-L1039",
                    quote=f'{{"sampling_rate", {rate}}}',
                )
                for preset, rate, lines in (
                    ("default", 250, "784, 821, 969 and 1006"),
                    ("auxiliary", 20, "797, 834, 982 and 1019"),
                    ("ancillary", 1, "809, 846, 994 and 1031"),
                )
            ),
            *(
                CitedSource(
                    source_id=f"muse_bled.{preset}.sample_rate",
                    title=f"Muse S and Muse 2 BLED112 {preset} preset",
                    document="BrainFlow 5.24.0, retrieved 2026-12-24",
                    locator=f"brainflow_boards.cpp, lines {muse_s} and {muse_2}",
                    url="https://github.com/brainflow-dev/brainflow/blob/"
                    "915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/"
                    "brainflow_boards.cpp#L393-L460",
                    quote=f'{{"sampling_rate", {rate}}}',
                )
                for preset, rate, muse_s, muse_2 in (
                    ("default", 256, 396, 430),
                    ("auxiliary", 52, 408, 442),
                )
            ),
            *(
                CitedSource(
                    source_id=f"muse_2016.{preset}.sample_rate",
                    title=f"Muse 2016 {preset} preset",
                    document="BrainFlow 5.24.0, retrieved 2026-12-24",
                    locator=f"brainflow_boards.cpp, lines {native} and {bled}",
                    url="https://github.com/brainflow-dev/brainflow/blob/"
                    "915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/"
                    "brainflow_boards.cpp#L737-L779",
                    quote=f'{{"sampling_rate", {rate}}}',
                )
                for preset, rate, native, bled in (
                    ("default", 256, 740, 762),
                    ("auxiliary", 52, 751, 773),
                )
            ),
            *(
                CitedSource(
                    source_id=f"{model}.sample_rate",
                    title=f"{title} default preset",
                    document="BrainFlow 5.24.0, retrieved 2026-12-24",
                    locator=f"brainflow_boards.cpp, line {line}",
                    url="https://github.com/brainflow-dev/brainflow/blob/"
                    "915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/"
                    f"brainflow_boards.cpp#L{line}",
                    quote=f'{{"sampling_rate", {rate}}}',
                )
                for model, title, rate, line in (
                    ("enophone", "Enophone", 250, 648),
                    ("freeeeg32", "FreeEEG32", 512, 362),
                    ("freeeeg128", "FreeEEG128", 256, 940),
                    ("ironbci_32", "IronBCI32", 512, 1149),
                )
            ),
            *(
                CitedSource(
                    source_id=f"callibri.{mode}.sample_rate",
                    title=f"Callibri {mode.upper()} driver settings",
                    document="BrainFlow 5.24.0, retrieved 2026-12-24",
                    locator=f"neuromd/callibri_{mode}.cpp, line 14",
                    url="https://github.com/brainflow-dev/brainflow/blob/"
                    "915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/"
                    f"neuromd/callibri_{mode}.cpp#L14",
                    quote=f"device_set_SamplingFrequency (device, SamplingFrequencyHz{rate})",
                )
                for mode, rate in (("eeg", 250), ("emg", 1000), ("ecg", 125))
            ),
            CitedSource(
                source_id="ti.ads1299.oscillator",
                title=_ADS1299_TITLE,
                document=_ADS1299_DOCUMENT,
                locator="Section 7.5 Electrical Characteristics, CLOCK, page 10",
                url=_ADS1299_URL,
                quote=(
                    "Internal oscillator clock frequency Nominal frequency 2.048 MHz; "
                    "TA = -40°C to +85°C ±2.5%"
                ),
            ),
            CitedSource(
                source_id="ti.ads1299.test_signal_frequency",
                title=_ADS1299_TITLE,
                document=_ADS1299_DOCUMENT,
                locator="Section 9.6.1.3 CONFIG2 register, Table 14, page 47",
                url=_ADS1299_URL,
                quote="00 : Pulsed at fCLK / 2^21; 01 : Pulsed at fCLK / 2^20",
            ),
            CitedSource(
                source_id="brainbit.eeg.sample_rate",
                title="BrainBit device recommendations",
                document="BrainBit Developer Zone, retrieved 2026-12-24",
                locator="BrainBit EEG channels and sampling frequency",
                url="https://sdk.brainbit.com/device-recommendation/",
                quote="a sampling frequency of 250 Hz",
            ),
            CitedSource(
                source_id="openbci.cyton.sample_rate",
                title="Cyton Data Format",
                document=_OPENBCI_DOCS,
                locator="website/docs/Cyton/03-Cyton_Data_Format.md, line 178",
                url=_OPENBCI_BLOB + "Cyton/03-Cyton_Data_Format.md",
                quote="For the sample rate, we set the default rate to 250 Hz.",
            ),
            CitedSource(
                source_id="openbci.cyton_daisy.sample_rate",
                title="Hardware FAQ",
                document=_OPENBCI_DOCS,
                locator="website/docs/FAQ/03-HardwareFAQ.md, line 17",
                url=_OPENBCI_BLOB + "FAQ/03-HardwareFAQ.md",
                quote=(
                    "The Cyton + Daisy is the same as the Cyton Board, but it also includes an "
                    "expansion module to increase the channel count to 16. "
                    "Data is sampled at 125Hz."
                ),
            ),
            CitedSource(
                source_id="openbci.cyton.test_signal",
                title="OpenBCI Cyton SDK, Test Signal Control Commands",
                document=_OPENBCI_DOCS,
                locator="website/docs/Cyton/04-OpenBCI_Cyton_SDK.md, lines 58-91",
                url=_OPENBCI_BLOB + "Cyton/04-OpenBCI_Cyton_SDK.md",
                quote=(
                    "A working Cyton or Daisy board will output square waves that are between "
                    "1855 - 1865 uVrms and 1.01% railed"
                ),
            ),
            CitedSource(
                source_id="brainflow.cyton.package_num",
                title="BrainFlow OpenBCI Cyton and Cyton+Daisy board parsers",
                document="brainflow-dev/brainflow, commit a2ddb720a167",
                locator=(
                    "src/board_controller/openbci/cyton.cpp line 91; "
                    "src/board_controller/openbci/cyton_daisy.cpp lines 91-99"
                ),
                url=(
                    "https://github.com/brainflow-dev/brainflow/blob/a2ddb720a167/"
                    "src/board_controller/openbci/cyton.cpp"
                ),
                quote=(
                    'package[board_descr["default"]["package_num_channel"].get<int> ()] '
                    "= (double)b[0];"
                ),
            ),
        )
    }
)
