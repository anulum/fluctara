# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EDF+ Annotations
r"""Parse the EDF+ time-stamped annotation list (TAL) — e.g. Sleep-EDF hypnograms.

An EDF+ file stores annotations in an ``"EDF Annotations"`` signal whose int16
samples are raw bytes, not physical values. Each record holds one or more TALs:

    Onset[0x15 Duration] 0x14 Text 0x14 [Text 0x14 ...] 0x00

where Onset (signed seconds) and the optional Duration are ASCII, ``0x15`` (`\x15`)
separates onset from duration, ``0x14`` (`\x14`) delimits the annotation text(s), and
``0x00`` terminates the TAL. The first TAL of each record is a time-keeping marker
with empty text (dropped here). This recovers the ``(onset, duration, text)`` list a
hypnogram encodes so a recording can be sliced by sleep stage.
"""

from __future__ import annotations

from dataclasses import dataclass

from fluctara.replay.edf import EdfReader

_ANNOTATION_LABEL = "EDF Annotations"
_TAL_TERMINATOR = b"\x00"
_TEXT_DELIMITER = b"\x14"
_DURATION_SEPARATOR = b"\x15"


@dataclass(frozen=True)
class Annotation:
    """One EDF+ annotation: onset and duration in seconds plus the label text."""

    onset_s: float
    duration_s: float
    text: str


def parse_tals(raw: bytes) -> list[Annotation]:
    """Parse the raw annotation-channel bytes into a list of annotations."""
    annotations: list[Annotation] = []
    for tal in raw.split(_TAL_TERMINATOR):
        if _TEXT_DELIMITER not in tal:
            continue
        head, _, rest = tal.partition(_TEXT_DELIMITER)
        if _DURATION_SEPARATOR in head:
            onset_bytes, _, duration_bytes = head.partition(_DURATION_SEPARATOR)
            onset = float(onset_bytes.decode("ascii", "replace"))
            duration = float(duration_bytes.decode("ascii", "replace"))
        else:
            onset = float(head.decode("ascii", "replace"))
            duration = 0.0
        for text_bytes in rest.split(_TEXT_DELIMITER):
            text = text_bytes.decode("ascii", "replace").strip()
            if text:
                annotations.append(Annotation(onset, duration, text))
    return annotations


def read_annotations(reader: EdfReader) -> list[Annotation]:
    """Read and parse the EDF+ annotation channel of ``reader``.

    Parameters
    ----------
    reader : EdfReader
        Recording reader providing the annotation channel.

    Returns
    -------
    list[Annotation]
        Annotations decoded from the recording.

    Raises
    ------
    ValueError
        If the file has no ``"EDF Annotations"`` channel.
    """
    labels = reader.signal_labels
    if _ANNOTATION_LABEL not in labels:
        raise ValueError("no 'EDF Annotations' channel in this EDF+ file")
    index = labels.index(_ANNOTATION_LABEL)
    raw = reader.read_digital(index).astype("<i2").tobytes()
    return parse_tals(raw)
