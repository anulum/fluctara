# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Configuration-file lint gate: YAML, Markdown and TOML, hook and CI on one release
"""The YAML, Markdown, shell-script and TOML linters run the same releases in the hook and in CI.

yamllint, pymarkdownlnt and shellcheck-py are frozen in ``.pre-commit-config.yaml`` and hash-locked
for the ``config-lint`` job; the two must name one release each, or a file that passes
locally can fail in CI. taplo is checksum-verified before it is unpacked, and each CI
step lints every tracked file of its type rather than a hand-kept list.
"""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOW = _ROOT / ".github" / "workflows" / "ci-static-analysis.yml"


def _hook_release(repo: str) -> str:
    """Return the release named in the frozen pre-commit pin of ``repo``."""
    config = (_ROOT / ".pre-commit-config.yaml").read_text()
    pattern = (
        rf"repo: https://github\.com/{re.escape(repo)}\n"
        r"\s+rev: [0-9a-f]{40}\s+# frozen: v([0-9.]+)"
    )
    pin = re.search(pattern, config)
    assert pin is not None, repo
    return pin.group(1)


def _locked(package: str) -> str:
    """Return the version the CI lint lock pins for ``package``."""
    lock = (_ROOT / "requirements/ci/requirements-ci-lint-py3.14.txt").read_text()
    pin = re.search(rf"^{re.escape(package)}==([0-9.]+) \\$", lock, re.MULTILINE)
    assert pin is not None, package
    return pin.group(1)


def test_hooks_and_ci_run_the_same_linter_releases() -> None:
    """The frozen hook releases equal the hash-locked CI releases."""
    assert _hook_release("adrienverge/yamllint") == _locked("yamllint")
    assert _hook_release("jackdewinter/pymarkdown") == _locked("pymarkdownlnt")
    assert _hook_release("shellcheck-py/shellcheck-py") == _locked("shellcheck-py")


def test_ci_installs_the_lock_with_hashes() -> None:
    """The config-lint job installs only the hash-locked requirements."""
    job = _WORKFLOW.read_text().split("  config-lint:")[1]
    assert "pip install --require-hashes -r requirements/ci/requirements-ci-lint-py3.14.txt" in job


def test_ci_verifies_taplo_before_unpacking() -> None:
    """The taplo archive's SHA-256 is checked before gunzip writes the binary."""
    job = _WORKFLOW.read_text().split("  config-lint:")[1]
    assert re.search(r'echo "[0-9a-f]{64}  \$RUNNER_TEMP/taplo\.gz"', job)
    assert job.index("sha256sum -c -") < job.index("gunzip")


def test_ci_lints_every_tracked_file_of_each_type() -> None:
    """Each lint step takes the tracked files from git, not a hand-kept list."""
    job = _WORKFLOW.read_text().split("  config-lint:")[1]
    assert "git ls-files -z '*.yml' '*.yaml' | xargs -0 yamllint --strict" in job
    assert (
        "git ls-files -z '*.md' ':!.github/pull_request_template.md'"
        ' | xargs -0 -n 8 -P "$(nproc)" pymarkdown scan'
    ) in " ".join(job.split("\n          "))
    assert "git ls-files -z '*.toml' | xargs -0 \"$RUNNER_TEMP/taplo\" fmt --check" in job
    assert "git ls-files -z '*.sh' | xargs -0 shellcheck" in job


def test_ci_runs_the_locked_shellcheck_release() -> None:
    """The shell lint step refuses to run unless ShellCheck is the locked release.

    shellcheck-py 0.11.0.1 ships ShellCheck 0.11.0; the runner image carries an older copy, so
    the step checks the version on ``PATH`` before it lints anything.
    """
    job = _WORKFLOW.read_text().split("  config-lint:")[1]
    release = ".".join(_locked("shellcheck-py").split(".")[:3])
    guard = f"shellcheck --version | grep -qx 'version: {release}'"
    assert guard in job
    assert job.index(guard) < job.index("xargs -0 shellcheck")
