# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Same-subject registration checks
"""Exercise the local OBJ exporter, including failed registration and overwrite."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from scripts.register_sensory_scan import main


def test_register_landmarks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recover rotation and translation. Reject unverified or reflected frames."""
    skin = tmp_path / "skin.obj"
    organ = tmp_path / "heart.obj"
    pairs = tmp_path / "pairs.json"
    out = tmp_path / "result.obj"
    skin.write_text("v -100 -200 -100\nv 100 200 -100\nv 0 200 100\nf 1 2 3\n")
    organ.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "register",
            str(skin),
            str(out),
            "--regional",
            "--organ",
            "Heart=" + str(organ),
            "--pairs",
            str(pairs),
            "--tolerance-mm",
            "0.01",
        ],
    )
    fit = [
        [[0, 0, 0], [1, 2, 3]],
        [[1, 0, 0], [1, 3, 3]],
        [[0, 1, 0], [0, 2, 3]],
        [[0, 0, 1], [1, 2, 4]],
    ]
    check = [[[2, 2, 2], [-1, 4, 5]]]
    for rows, validation in [
        (fit, []),
        (fit, fit[:1]),
        (fit, [[[2, 2, 2], [-1, 4, 6]]]),
        (fit[:3] + [[[1, 1, 0], [0, 3, 3]]], check),
        (fit[:3] + [[[0, 0, 1], [1, 2, 2]]], check),
    ]:
        pairs.write_text(json.dumps(dict(fit=rows, check=validation)))
        with pytest.raises(ValueError):
            main()
        assert not out.exists()
    pairs.write_text(json.dumps(dict(fit=fit, check=check)))
    main()
    lines = out.read_text().splitlines()
    assert lines[0] == "o FLUCTARA-Region"
    assert lines[5] == "o FLUCTARA-Heart"
    assert lines[6] == "v 1.00000 2.00000 3.00000"
    assert lines[-1] == "f 4 5 6"
    with pytest.raises(FileExistsError):
        main()
