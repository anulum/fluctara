# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Official BIDS validator command
"""Locate the optional BIDS validator and run its two commands."""

from __future__ import annotations

import math
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from fluctara.research.bids_validator_report import parse_official_bids_validator_report


@dataclass(frozen=True, slots=True)
class BidsValidatorTimeouts:
    """Set per-command waiting limits for the official validator.

    Attributes
    ----------
    version_s : float
        Seconds to wait for the version query.
    validation_s : float
        Seconds to wait for the dataset check.

    Raises
    ------
    ValueError
        If either limit is negative or non-finite. Zero allows no wait.
    """

    version_s: float = 15
    validation_s: float = 60

    def __post_init__(self) -> None:
        """Reject limits that cannot define a finite deadline."""
        for seconds in (self.version_s, self.validation_s):
            if not math.isfinite(seconds) or seconds < 0:
                raise ValueError("Validator timeouts must be finite and nonnegative.")


DEFAULT_VALIDATOR_TIMEOUTS = BidsValidatorTimeouts()


def run_official_bids_validator(
    root: Path,
    *,
    validator_bin: str | None = None,
    timeouts: BidsValidatorTimeouts = DEFAULT_VALIDATOR_TIMEOUTS,
) -> tuple[bool, tuple[str, ...], str | None]:
    """Run the official ``bids-validator`` CLI on ``root`` when one is available.

    A validator that cannot start, times out, or prints no JSON report counts as a run
    with one error, so a required validation never passes by accident.

    Parameters
    ----------
    root : Path
        The dataset root.
    validator_bin : str | None
        Explicit executable; otherwise ``FLUCTARA_BIDS_VALIDATOR_BIN``, then
        ``bids-validator`` on ``PATH``.
    timeouts : BidsValidatorTimeouts
        Separate waiting limits for the version query and dataset validation.

    Returns
    -------
    tuple[bool, tuple[str, ...], str | None]
        Whether a validator ran, its errors, and the version it reported. With no
        executable at all the result is ``(False, (), None)``.
    """
    resolved = (
        validator_bin
        or os.environ.get("FLUCTARA_BIDS_VALIDATOR_BIN")
        or shutil.which("bids-validator")
    )
    if not resolved:
        return False, (), None

    try:
        ver_proc = subprocess.run(
            [resolved, "--version"],
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=timeouts.version_s,
        )
        proc = subprocess.run(
            [resolved, "--json", str(root)],
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=timeouts.validation_s,
        )
    except (OSError, ValueError) as exc:
        return True, (f"Official bids-validator failed to execute: {exc}",), None
    except subprocess.TimeoutExpired as exc:
        return True, (f"Official bids-validator timed out after {exc.timeout} s.",), None
    version = (ver_proc.stdout or ver_proc.stderr).strip().rpartition("\n")[-1].strip() or None
    output = proc.stdout if proc.stdout.strip() else proc.stderr
    errors = parse_official_bids_validator_report(output, returncode=proc.returncode)
    return True, errors, version
