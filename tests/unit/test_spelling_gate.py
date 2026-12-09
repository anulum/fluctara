# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Spelling gate: the hook and CI run one typos release over one configuration
"""The spelling gate stays one tool, one release and one vocabulary.

The pre-commit hook and the ``spelling`` CI job must run the same typos release, or a
commit that passes locally can fail in CI (or the reverse). The configuration only
accepts words as they are spelt: an entry that maps a word to a different spelling
would silently rewrite text instead of reporting it.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]


def _ci_release() -> str:
    """Return the typos release the CI job downloads."""
    workflow = (_ROOT / ".github" / "workflows" / "ci-static-analysis.yml").read_text()
    releases: set[str] = set(re.findall(r"crate-ci/typos/releases/download/v([0-9.]+)/", workflow))
    assert len(releases) == 1, releases
    return releases.pop()


def test_hook_and_ci_run_the_same_typos_release() -> None:
    """The pre-commit pin names the release the CI job installs."""
    config = (_ROOT / ".pre-commit-config.yaml").read_text()
    hook = re.search(
        r"repo: https://github\.com/crate-ci/typos\n\s+rev: ([0-9a-f]{40})\s+# frozen: v([0-9.]+)",
        config,
    )
    assert hook is not None
    assert hook.group(2) == _ci_release()


def test_ci_verifies_the_release_archive() -> None:
    """The CI job checks the archive's SHA-256 before it unpacks the binary."""
    workflow = (_ROOT / ".github" / "workflows" / "ci-static-analysis.yml").read_text()
    job = workflow[workflow.index("  spelling:") :]
    assert re.search(r'echo "[0-9a-f]{64}  \$RUNNER_TEMP/typos\.tar\.gz"', job)
    assert job.index("sha256sum -c -") < job.index("tar -xzf")


def test_vocabulary_only_accepts_words_as_spelt() -> None:
    """Every vocabulary entry maps a word to itself; none rewrites one into another."""
    config = tomllib.loads((_ROOT / ".typos.toml").read_text())
    words = config["default"]["extend-words"]
    assert words
    assert all(key == value for key, value in words.items())


def test_only_translations_and_generated_inventories_are_out_of_scope() -> None:
    """The exclusions cover the non-English locales and the generated SBOMs, nothing else."""
    config = tomllib.loads((_ROOT / ".typos.toml").read_text())
    assert config["files"]["extend-exclude"] == [
        "operations/locales/",
        "src/fluctara/i18n/locales/",
        "docs/trust/sbom/",
    ]
