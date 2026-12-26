# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainVision label fidelity
"""Check BrainVision column identity, marker fields and BIDS channel names."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from fluctara.clinicalvalidation.research_export_compat import erase_user_data
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.research import (
    BidsChannelSpec,
    BidsEventRecord,
    read_brainvision_eeg,
    write_brainvision_eeg,
)

pytestmark = pytest.mark.usefixtures("pro_members")


def recording(directory: Path) -> tuple[Path, Path, Path]:
    """Write two distinct signals so a channel swap is observable."""
    return write_brainvision_eeg(
        directory,
        "rest",
        channels=(BidsChannelSpec("Cz"), BidsChannelSpec("Fz")),
        samples_uv=((12.0, -3.0),),
        sampling_frequency_hz=250,
    )


def test_header_channel_numbers_determine_sample_order(tmp_path: Path) -> None:
    """Text order must not move a voltage from one electrode to another."""
    header, _, _ = recording(tmp_path)
    text = header.read_text(encoding="utf-8")
    header.write_text(
        text.replace("Ch1=Cz,,1,uV\nCh2=Fz,,1,uV", "Ch2=Fz,,1,uV\nCh1=Cz,,1,uV"), encoding="utf-8"
    )
    names, _, rows = read_brainvision_eeg(header)
    assert dict(zip(names, rows[0], strict=True)) == {"Cz": 12.0, "Fz": -3.0}


@pytest.mark.parametrize("number", ["0", "1", "3"])
def test_ambiguous_channel_numbering_is_refused(tmp_path: Path, number: str) -> None:
    """Duplicate, zero and missing column numbers cannot label a complete matrix."""
    header, _, _ = recording(tmp_path)
    text = header.read_text(encoding="utf-8")
    header.write_text(text.replace("Ch2=", f"Ch{number}="), encoding="utf-8")
    with pytest.raises(ValueError, match="BrainVision"):
        read_brainvision_eeg(header)


def test_commas_survive_channel_and_marker_encoding(tmp_path: Path) -> None:
    """The delimiter placeholder leaves all subsequent fields intact."""
    header, marker, _ = write_brainvision_eeg(
        tmp_path,
        "evoked",
        channels=(BidsChannelSpec("Cz,ľavý,1", units="µV"),),
        samples_uv=((4.0,),),
        sampling_frequency_hz=250,
        events=(BidsEventRecord(0.0, 0.004, "start,run;1"),),
    )
    assert r"Ch1=Cz\1ľavý\11,,1,µV" in header.read_text(encoding="utf-8").splitlines()
    assert r"Mk2=Stimulus,start\1run;1,1,1,0" in marker.read_text(encoding="utf-8").splitlines()
    assert read_brainvision_eeg(header) == (["Cz,ľavý,1"], 250, [[4.0]])


@pytest.mark.parametrize(
    ("name", "unit", "event"),
    [
        ("Cz\nFz", "uV", "cue"),
        ("Cz", "uV\rnext", "cue"),
        ("Cz", "uV", "start\u2028stop"),
        ("Cz", "µV,V", "cue"),
        (r"Cz\1", "uV", "cue"),
        ("Cz", "uV", r"cue\1"),
        ("Cz\x00", "uV", "cue"),
    ],
)
def test_unrepresentable_text_preserves_existing_recording(
    tmp_path: Path, name: str, unit: str, event: str
) -> None:
    """A field that changes the layout must fail before the first write."""
    paths = recording(tmp_path)
    original = [path.read_bytes() for path in paths]
    with pytest.raises(ValueError, match="BrainVision"):
        write_brainvision_eeg(
            tmp_path,
            "rest",
            channels=(BidsChannelSpec(name, units=unit),),
            samples_uv=((9.0,),),
            sampling_frequency_hz=128,
            events=(BidsEventRecord(0, 0, event),),
        )
    assert [path.read_bytes() for path in paths] == original


def test_bids_archive_channel_names_match_the_channels_table(client: TestClient) -> None:
    """The authenticated archive must validate with a comma in a channel name."""
    account = str(uuid4())
    client.headers["Authorization"] = f"Bearer {create_token(account, get_auth_secret())}"
    row = {"participant_id": "p", "sampling_rate": 250, "channels": {"Cz,ref": 11.0}}
    try:
        reply = client.post(
            "/api/v2/research-export/export", json={"format": "bids", "data": {"eeg": [row]}}
        )
        assert reply.status_code == 200
        with ZipFile(BytesIO(reply.content)) as archive:
            (header,) = [name for name in archive.namelist() if name.endswith(".vhdr")]
            (table,) = [name for name in archive.namelist() if name.endswith("_channels.tsv")]
            assert rb"Ch1=Cz\1ref,,1,uV" in archive.read(header)
            assert b"Cz,ref\t" in archive.read(table)
    finally:
        erase_user_data(account)


def test_multiline_file_stem_is_refused_before_writing(tmp_path: Path) -> None:
    """The data and marker references must each occupy exactly one header line."""
    with pytest.raises(ValueError, match="BrainVision stem"):
        write_brainvision_eeg(
            tmp_path,
            "rest\nnext",
            channels=(BidsChannelSpec("Cz"),),
            samples_uv=((1.0,),),
            sampling_frequency_hz=250,
        )
    assert list(tmp_path.iterdir()) == []
