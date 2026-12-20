# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Python documentation regression controls
"""Exercise the installed documentation tools against isolated source files."""

from pathlib import Path

import pytest
from tools.check_docstrings import check

_VALID = '''"""Signal utilities."""

def gain(sample: float) -> float:
    """Double a sample.

    Parameters
    ----------
    sample : float
        Signal amplitude.

    Returns
    -------
    float
        Twice the input.
    """
    return 2 * sample
'''


@pytest.mark.parametrize(
    ("source", "finding"),
    [
        (_VALID, ""),
        (
            '"""Signal utilities."""\n\nclass Filter:\n    """Sample filter."""\n\n'
            "    def __init__(self) -> None:\n        self.samples = []\n",
            "D107",
        ),
        (
            '"""Signal utilities."""\n\n'
            "def gain(sample: float) -> float:  # noqa: D103\n    return 2 * sample\n",
            "D103",
        ),
        (_VALID.replace("Double a sample.", "Double a sample"), "D400"),
        (_VALID.replace("sample : float", "previous : float"), "DOC103"),
        (_VALID.replace("sample : float", "sample : str"), "DOC105"),
        (_VALID.replace("sample: float)", "sample: float, offset: float)"), "DOC101"),
    ],
)
def test_documentation_contract(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str, finding: str
) -> None:
    """Require the correct diagnostic and exit status for each independent defect."""
    (tmp_path / "signal.py").write_text(source, encoding="utf-8")
    assert check(tmp_path) == int(bool(finding))
    output = capsys.readouterr().out
    assert finding in output
    assert output.count(" = 0") == (2 if finding else 3)


def test_refuse_empty_or_suppressed_source(tmp_path: Path) -> None:
    """Prevent an empty scope or per-definition exception from producing green results."""
    with pytest.raises(ValueError, match="No Python modules"):
        check(tmp_path)
    (tmp_path / "signal.py").write_text(_VALID + "# noqa: DOC103\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Suppressed"):
        check(tmp_path)
