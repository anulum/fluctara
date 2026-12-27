#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local CI preflight

"""Local mirror of the CI gate chain.

Runs the lint/type/security/test gates in CI order with fail-fast
semantics, so a push never discovers locally-reproducible breakage in
CI. Fast static gates always run; ``--no-tests`` skips Python and Rust test gates
(the full suite is long — run it before version or facade pushes);
``--coverage`` runs pytest with the CI coverage floor instead of the
plain suite. Rust gates run whenever ``cargo`` is on PATH.

The pytest gates run ``tests/`` like the CI unit and coverage jobs, including the
TestClient files in ``tests/e2e``. The real-browser files, which CI runs in its own
browser-smoke job, are left out of those gates and run afterwards with that job's
command; as in CI, a skipped browser test fails the gate.

Each gate runs the command CI runs. ``tools/audit_ci_command_parity.py`` proves it
from the files: every gate here runs in a CI step, and every CI gate command is here,
or recorded in ``tools/ci_command_parity.json`` with the reason it runs only in CI.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PY = sys.executable
_RUST_WORKSPACE = ROOT / "fluctara-rs"

# Host database and token-signing settings leaking from an interactive service
# shell make suite runs stateful or silently change the token format; CI runners
# never have them set.
_SESSION_VARS = (
    "FLUCTARA_AUTH_DB_PATH",
    "FLUCTARA_RIGHTS_DB_PATH",
    "FLUCTARA_PRIVACY_HMAC_KEY",
    "FLUCTARA_ORM_DB_PATH",
    "FLUCTARA_MAIL_DB_PATH",
    "FLUCTARA_DB_PATH",
    # Token-format tests pin both migration branches. An operator's active
    # signing environment must not silently switch the whole local suite to
    # Ed25519 or close the legacy window underneath legacy-format fixtures.
    "FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY",
    "FLUCTARA_TOKEN_SIGNING_KID",
    "FLUCTARA_TOKEN_VERIFY_KEYS",
    "FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC",
)

#: Paths CI lints and formats; the gates below run CI's exact commands.
LINT_PATHS: tuple[str, ...] = (
    "src/",
    "tests/",
    "tools/",
    "scripts/",
    "benchmarks/",
    "examples/",
    "validation/",
)
_GIT_HOOK_FILES: tuple[str, ...] = (
    "tools/check_commit_attribution.py",
    "tools/install_git_hooks.py",
    "tools/tests/test_commit_attribution.py",
    "tools/tests/test_git_hook_installation.py",
)

_ATLAS_ARCHIVE = "${RUNNER_TEMP}/research-atlas.zip"
STATIC_GATES: list[tuple[str, list[str], Path]] = [
    (
        "CI workflow modularity",
        [_PY, "tools/audit_ci_workflow_modularity.py"],
        ROOT,
    ),
    ("CI command parity", [_PY, "tools/audit_ci_command_parity.py"], ROOT),
    ("CI environment contract", [_PY, "tools/ci_environment_gate.py"], ROOT),
    ("actionlint", ["actionlint"], ROOT),
    ("Dockerfile lint", ["bash", "tools/lint_dockerfiles.sh"], ROOT),
    ("Dockerfile lint controls", ["bash", "tools/test_dockerfile_lint.sh"], ROOT),
    ("environment alignment", [_PY, "tools/check_environment_alignment.py"], ROOT),
    ("evidence contract", [_PY, "tools/check_evidence_contract.py"], ROOT),
    ("ruff check", [_PY, "-m", "ruff", "check", *LINT_PATHS], ROOT),
    ("ruff format", [_PY, "-m", "ruff", "format", "--check", *LINT_PATHS], ROOT),
    ("API refusals", [_PY, "tools/check_response_refusals.py"], ROOT),
    ("complexity ratchet", [_PY, "tools/check_complexity.py"], ROOT),
    (
        "mypy (whole tree)",
        [
            _PY,
            "-m",
            "mypy",
            "--strict",
            "src/fluctara/",
            "tests",
            "benchmarks",
            "examples",
            "validation",
        ],
        ROOT,
    ),
    ("mypy (git hooks)", [_PY, "-m", "mypy", "--strict", *_GIT_HOOK_FILES], ROOT),
    ("pyright", [_PY, "-m", "pyright"], ROOT),
    ("Alembic schema drift", [_PY, "tools/check_alembic_drift.py"], ROOT),
    ("REUSE compliance", ["reuse", "lint"], ROOT),
    (
        "bandit (medium+)",
        [_PY, "-m", "bandit", "-r", "src", "--severity-level", "medium"],
        ROOT,
    ),
    ("documentation ceilings", [_PY, "tools/documentation_audit.py"], ROOT),
    ("native docs self-test", [_PY, "tools/native_doc_gate.py", "--self-test"], ROOT),
    ("manual formula renderer", ["bash", "tools/install_manual_assets.sh"], ROOT),
    ("product manual", [_PY, "-m", "mkdocs", "build", "--strict"], ROOT),
    ("manual llms.txt", [_PY, "tools/manual_llms_txt.py", "--check"], ROOT),
    ("dated changelog preview", [_PY, "tools/render_changelog.py", "--check"], ROOT),
    (
        "Sphinx reference",
        [_PY, "-m", "sphinx", "-W", "--keep-going", "-b", "html", "docs/sphinx", "build/sphinx"],
        ROOT,
    ),
    ("versioned manual", ["bash", "tools/build_versioned_manual.sh", "--verify"], ROOT),
    (
        "documentation check tools",
        ["bash", "tools/install_docs_check_tools.sh", "build/docs-tools"],
        ROOT,
    ),
    (
        "documentation prose",
        ["build/docs-tools/vale", "docs/manual", "docs/sphinx", "docs/site"],
        ROOT,
    ),
    (
        "rendered documentation links",
        [
            _PY,
            "tools/check_docs_links.py",
            "--root",
            "build",
            "--site",
            "docs/site",
            "--cache",
            "build/docs-link-cache",
            "--lychee",
            "build/docs-tools/lychee",
        ],
        ROOT,
    ),
    (
        "rendered documentation accessibility",
        [
            _PY,
            "tools/check_docs_accessibility.py",
            "--manual",
            "build/manual",
            "--sphinx",
            "build/sphinx",
            "--site",
            "docs/site",
            "--axe",
            "build/docs-tools/axe.min.js",
            "--report",
            "build/docs-accessibility.json",
        ],
        ROOT,
    ),
    *(
        (f"public schema {schema}", [_PY, "-m", "json.tool", f"schemas/{schema}"], ROOT)
        for schema in (
            "fluctara.public-catalogue-publication.v3.schema.json",
            "fluctara.public-evidence-publication.v1.schema.json",
            "fluctara.public-reliability-publication.v1.schema.json",
        )
    ),
    (
        "public catalogue",
        [
            _PY,
            "-m",
            "tools.public_catalogue_site",
            "validate",
            "--publication",
            "docs/site/data/public_catalogue.json",
            "--offers",
            "operations/catalogue/build_offers.json",
            "--phase-plans",
            "operations/catalogue/offer_phase_plans.json",
            "--previews",
            "operations/catalogue/offer_previews.json",
            "--skus",
            "operations/catalogue/offer_skus.json",
            "--site",
            "docs/site",
        ],
        ROOT,
    ),
    (
        "public evidence",
        [
            _PY,
            "-m",
            "tools.public_evidence_site",
            "validate",
            "--publication",
            "docs/site/data/public_evidence.json",
            "--site",
            "docs/site",
        ],
        ROOT,
    ),
    (
        "public reliability ledger",
        [
            _PY,
            "-m",
            "tools.public_reliability_site",
            "validate",
            "--publication",
            "docs/site/data/public_reliability.json",
            "--site",
            "docs/site",
        ],
        ROOT,
    ),
    (
        "technical SEO",
        [_PY, "-m", "tools.public_seo_site", "validate", "--site", "docs/site"],
        ROOT,
    ),
    (
        "technical SEO self-test",
        [_PY, "-m", "tools.public_seo_site", "self-test", "--site", "docs/site"],
        ROOT,
    ),
    ("search operations", [_PY, "-m", "tools.public_search_operations", "validate"], ROOT),
    (
        "search operations self-test",
        [_PY, "-m", "tools.public_search_operations", "self-test"],
        ROOT,
    ),
    ("Atlas sections", [_PY, "scripts/atlas_sections.py"], ROOT),
    ("Atlas pages", [_PY, "-m", "tools.public_atlas_site", "--check", "--site", "docs/site"], ROOT),
    ("Atlas archive", [_PY, "scripts/build_sensory_atlas.py", _ATLAS_ARCHIVE], ROOT),
    ("public site", [_PY, "tools/public_site_gate.py", "--site", "docs/site"], ROOT),
]

#: Real-browser tests; CI runs them only in the browser-smoke job of ci-product-validation.yml.
BROWSER_TEST_FILES: tuple[str, ...] = (
    "tests/e2e/test_panel_smoke.py",
    "tests/e2e/test_public_site_layout.py",
    "tests/e2e/test_holonomic_atlas.py",
    "tests/e2e/test_sensory_atlas_bundle_offline.py",
    "tests/e2e/test_atlas_projection.py",
    "tests/e2e/test_sensory_surface_map.py",
    "tests/e2e/test_public_sensory_page.py",
    "tests/e2e/test_public_share.py",
    "tests/e2e/test_purchase_recovery.py",
    "tests/e2e/test_public_journey_gate.py",
)
#: Browser qualifications the browser-smoke job also runs; pytest never collects them
#: from ``tests/`` because their names do not start with ``test_``.
BROWSER_QUALIFICATION_FILES: tuple[str, ...] = ("tests/e2e/qualify_sleep_observation_panel.py",)
#: The browser lock includes NiBabel. Also run these modules there with skips
#: forbidden, while keeping them in the normal unit and coverage suites.
NIFTI_TEST_FILES: tuple[str, ...] = (
    "tests/unit/test_compare_sensory_masks.py",
    "tests/unit/test_sensory_ct.py",
    "tests/unit/test_sensory_mask_comparison_schema.py",
    "tests/unit/test_sensory_motion_validation.py",
)
_WITHOUT_BROWSER_TESTS = [f"--ignore={path}" for path in BROWSER_TEST_FILES]

PYTEST_GATE: tuple[str, list[str], Path] = (
    "pytest",
    [
        _PY,
        "-m",
        "pytest",
        "tests/",
        "-x",
        "--tb=short",
        "-q",
        "--timeout=600",
        *_WITHOUT_BROWSER_TESTS,
    ],
    ROOT,
)

# The floor is the unit-lane floor of ci-coverage-evidence.yml: the fourteen
# unit shards run this suite. The combined floor there also counts the
# PostgreSQL, Studio and Rust runtime lanes, which a plain local run lacks.
COVERAGE_GATE: tuple[str, list[str], Path] = (
    "pytest (coverage floor)",
    [
        _PY,
        "-m",
        "pytest",
        "tests/",
        "--tb=short",
        "-q",
        "--timeout=600",
        "--cov=src/fluctara",
        "--cov-report=term-missing",
        "--cov-fail-under=99.81",
        "--cov-precision=2",
        *_WITHOUT_BROWSER_TESTS,
    ],
    ROOT,
)

BROWSER_GATE: tuple[str, list[str], Path] = (
    "pytest (browser smoke)",
    [
        _PY,
        "-m",
        "pytest",
        *BROWSER_TEST_FILES,
        *BROWSER_QUALIFICATION_FILES,
        *NIFTI_TEST_FILES,
        "-q",
        "-rs",
        "--timeout=600",
    ],
    ROOT,
)

RUST_GATES: list[tuple[str, list[str], Path]] = [
    ("Rust dependency policy", ["cargo", "deny", "--locked", "check"], _RUST_WORKSPACE),
    ("cargo fmt", ["cargo", "fmt", "--all", "--", "--check"], _RUST_WORKSPACE),
    (
        "cargo clippy",
        ["cargo", "clippy", "--all-targets", "--", "-D", "warnings"],
        _RUST_WORKSPACE,
    ),
    (
        "cargo doc",
        ["env", "RUSTDOCFLAGS=-D warnings", "cargo", "doc", "--workspace", "--no-deps"],
        _RUST_WORKSPACE,
    ),
    (
        "cargo doctest",
        ["env", "RUSTDOCFLAGS=-D warnings", "cargo", "test", "--doc", "--workspace"],
        _RUST_WORKSPACE,
    ),
    ("cargo test", ["cargo", "test", "--all"], _RUST_WORKSPACE),
]


#: Focused Python test and example gates exercised by CI and local preflight.
PYTHON_RIGOUR_GATES: tuple[tuple[str, list[str], Path], ...] = (
    ("Python test dependencies", [_PY, "-m", "pip", "check"], ROOT),
    (
        "randomized Python contracts with runtime type checking",
        [
            _PY,
            "-m",
            "pytest",
            "--randomly-seed=default",
            "--typeguard-packages=fluctara.edge_runtime.runtime,fluctara.embed,fluctara.replay.edf",
            "--typeguard-collection-check-strategy=ALL_ITEMS",
            "--tb=short",
            "--timeout=600",
            "tests/unit/test_embed_contract.py",
            "tests/unit/test_embed_session.py",
            "tests/unit/test_replay_edf.py",
            "tests/unit/test_edge_runtime.py::test_real_local_flow_compiles_conditions_syncs_and_deletes",
        ],
        ROOT,
    ),
    (
        "EDF reader doctest",
        [
            _PY,
            "-m",
            "pytest",
            "--doctest-modules",
            "src/fluctara/replay/edf.py",
            "--tb=short",
            "--timeout=600",
        ],
        ROOT,
    ),
    ("notebook examples", [_PY, "tools/run_notebook_examples.py"], ROOT),
)

#: Rust gates that run tests, left out with ``--no-tests`` like the Python suite.
_RUST_TEST_GATES = frozenset({"cargo doctest", "cargo test"})


def _skipped(output: str) -> bool:
    """Return whether a pytest run's output reports skipped tests."""
    return re.search(r"\bskipped\b", output) is not None


def run_gate(name: str, cmd: list[str], cwd: Path, *, forbid_skips: bool = False) -> bool:
    """Run one gate command, print PASS/FAIL with timing, return success.

    With ``forbid_skips`` a run that passes but reports skipped tests fails, as the CI
    browser-smoke job does.
    """
    env = os.environ.copy()
    for var in _SESSION_VARS:
        env.pop(var, None)

    t0 = time.monotonic()
    with ExitStack() as stack:
        # Match the Pages command without interpreting shell syntax or reusing
        # the caller's output directory. The builder requires a new path.
        if cmd[-1:] == [_ATLAS_ARCHIVE]:
            scratch = stack.enter_context(tempfile.TemporaryDirectory(prefix="fluctara-atlas-"))
            cmd = [*cmd[:-1], str(Path(scratch) / "research-atlas.zip")]
        result = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
    elapsed = time.monotonic() - t0
    skipped = forbid_skips and _skipped(result.stdout)
    if result.returncode == 0 and not skipped:
        print(f"  PASS  {name} ({elapsed:.1f}s)")
        return True
    reason = " — tests were skipped" if result.returncode == 0 else ""
    print(f"  FAIL  {name} ({elapsed:.1f}s){reason}")
    if result.stdout.strip():
        for line in result.stdout.strip().splitlines()[-15:]:
            print(f"        {line}")
    if result.stderr.strip():
        for line in result.stderr.strip().splitlines()[-15:]:
            print(f"        {line}")
    return False


def main() -> int:
    """Run the selected preflight gates; return the process exit code."""
    coverage = "--coverage" in sys.argv
    skip_tests = "--no-tests" in sys.argv
    has_cargo = shutil.which("cargo") is not None

    gates: list[tuple[str, list[str], Path]] = list(STATIC_GATES)
    if not skip_tests:
        gates.extend(PYTHON_RIGOUR_GATES)
        gates.append(COVERAGE_GATE if coverage else PYTEST_GATE)
        gates.append(BROWSER_GATE)
    if has_cargo:
        gates.extend(
            gate for gate in RUST_GATES if not skip_tests or gate[0] not in _RUST_TEST_GATES
        )

    parts = [f"{len(gates)} gates"]
    if skip_tests:
        parts.append("tests skipped")
    if coverage:
        parts.append("coverage floor")
    if not has_cargo:
        parts.append("no cargo")
    print(f"preflight: {', '.join(parts)}")
    print()

    t_start = time.monotonic()
    failed: list[str] = []
    for name, cmd, cwd in gates:
        if not run_gate(name, cmd, cwd, forbid_skips=name == BROWSER_GATE[0]):
            failed.append(name)
            break  # fail fast

    elapsed = time.monotonic() - t_start
    print()
    if failed:
        print(f"BLOCKED: {', '.join(failed)} ({elapsed:.1f}s)")
        return 1
    print(f"ALL CLEAR: local gates passed ({elapsed:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
