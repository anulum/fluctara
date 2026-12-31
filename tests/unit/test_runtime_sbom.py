# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproducible Python Runtime SBOM Tests
"""Behavioural tests for the checked runtime SBOM maintenance boundary."""

from __future__ import annotations

import json
import runpy
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from tools.runtime_sbom import (
    CYCLONEDX_LIBRARY_VERSION,
    CYCLONEDX_VERSION,
    LOCK_RELATIVE_PATH,
    SBOM_RELATIVE_PATH,
    UV_VERSION,
    generate_runtime_sbom,
    main,
    validate_runtime_sbom,
)

HASH_ALPHA = "a" * 64
HASH_BETA = "b" * 64


def _component(name: str, version: str, reference: str, digest: str) -> dict[str, Any]:
    return {
        "bom-ref": reference,
        "externalReferences": [
            {
                "hashes": [{"alg": "SHA-256", "content": digest}],
                "type": "distribution",
                "url": f"https://pypi.org/simple/{name}/",
            }
        ],
        "name": name,
        "purl": f"pkg:pypi/{name}@{version}",
        "type": "library",
        "version": version,
    }


def _sbom() -> dict[str, Any]:
    return {
        "bomFormat": "CycloneDX",
        "components": [
            _component("alpha", "1.0", "requirements-L3", HASH_ALPHA),
            _component("beta", "2.0", "requirements-L5", HASH_BETA),
        ],
        "dependencies": [{"ref": "requirements-L3"}, {"ref": "requirements-L5"}],
        "metadata": {
            "properties": [{"name": "cdx:reproducible", "value": "true"}],
            "tools": {
                "components": [
                    {"name": "cyclonedx-py", "version": CYCLONEDX_VERSION},
                    {
                        "name": "cyclonedx-python-lib",
                        "version": CYCLONEDX_LIBRARY_VERSION,
                    },
                ]
            },
        },
        "specVersion": "1.6",
        "version": 1,
    }


def _write_fixture(root: Path, *, sbom: object | None = None) -> None:
    (root / "pyproject.toml").write_text(
        """[project]
dependencies = ["Alpha>=1"]

[project.optional-dependencies]
all = ["beta[extra]>=2"]
""",
        encoding="utf-8",
    )
    lock = root / LOCK_RELATIVE_PATH
    lock.parent.mkdir(parents=True)
    lock.write_text(
        f"""# generated fixture
alpha==1.0 \\
    --hash=sha256:{HASH_ALPHA}
beta==2.0 \\
    --hash=sha256:{HASH_BETA}
""",
        encoding="utf-8",
    )
    (root / SBOM_RELATIVE_PATH).write_text(
        json.dumps(_sbom() if sbom is None else sbom, indent=2) + "\n",
        encoding="utf-8",
    )


def _mutated_fixture(tmp_path: Path, mutate: Callable[[dict[str, Any]], None]) -> tuple[str, ...]:
    document = _sbom()
    mutate(document)
    _write_fixture(tmp_path, sbom=document)
    return validate_runtime_sbom(tmp_path).errors


def test_committed_runtime_sbom_is_current_and_complete() -> None:
    """Validate the actual committed runtime graph, generator provenance and distribution hashes."""
    report = validate_runtime_sbom()
    assert report.ok
    assert report.errors == ()
    # 80 since the OpenTelemetry 1.45.2 exporters pulled in requests and charset-normalizer.
    assert report.packages == 80
    # 33 since cbor2 is declared: our own code reads the answers of a passkey with it.
    assert report.direct_dependencies == 33


def test_valid_fixture_and_check_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Accept matching pinned inputs and report their package and direct-dependency counts."""
    _write_fixture(tmp_path)
    report = validate_runtime_sbom(tmp_path)
    assert report.ok
    assert report.packages == 2
    assert report.direct_dependencies == 2
    assert main(["--root", str(tmp_path), "check"]) == 0
    assert capsys.readouterr().out == "runtime SBOM valid: 2 packages, 2 direct dependencies\n"


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda value: value.update({"bomFormat": "SPDX"}), "bomFormat must be"),
        (lambda value: value.update({"specVersion": "1.5"}), "specVersion must be"),
        (lambda value: value.update({"serialNumber": "urn:uuid:test"}), "omit serialNumber"),
        (
            lambda value: value["metadata"].update({"timestamp": "2026-09-01T00:00:00Z"}),
            "omit metadata.timestamp",
        ),
        (
            lambda value: value["metadata"].update({"properties": []}),
            "cdx:reproducible=true",
        ),
        (
            lambda value: value["metadata"]["tools"].update({"components": []}),
            "generator cyclonedx-py",
        ),
        (
            lambda value: value["components"][0].update({"version": "1.1"}),
            "version does not match",
        ),
        (
            lambda value: value["components"][0].update({"purl": "pkg:pypi/wrong@1.0"}),
            "unexpected purl",
        ),
        (
            lambda value: value["components"][0].update({"externalReferences": []}),
            "hashes do not match",
        ),
        (
            lambda value: value["components"].append(
                _component("gamma", "3.0", "requirements-L7", "c" * 64)
            ),
            "component missing from runtime lock",
        ),
        (
            lambda value: value["components"].pop(),
            "runtime lock package missing from SBOM",
        ),
        (
            lambda value: value.update({"dependencies": [{"ref": "unknown"}]}),
            "exactly match component bom-refs",
        ),
    ],
)
def test_sbom_drift_is_rejected(
    tmp_path: Path,
    mutate: Callable[[dict[str, Any]], None],
    expected: str,
) -> None:
    """Reject altered formats, provenance, identities, versions, hashes or dependency references."""
    assert any(expected in error for error in _mutated_fixture(tmp_path, mutate))


def test_lock_rejects_missing_direct_unhashed_and_duplicate_packages(tmp_path: Path) -> None:
    """Report unsealed and duplicate pins without counting them as resolved direct dependencies."""
    _write_fixture(tmp_path)
    (tmp_path / LOCK_RELATIVE_PATH).write_text(
        f"""alpha==1.0
beta==2.0 \\
    --hash=sha256:{HASH_BETA}
beta==2.1 \\
    --hash=sha256:{HASH_BETA}
""",
        encoding="utf-8",
    )
    errors = validate_runtime_sbom(tmp_path).errors
    assert "runtime lock package has no SHA-256 hashes: alpha" in errors
    assert "duplicate package in runtime lock: beta" in errors
    assert "direct runtime dependency missing from lock: alpha" in errors


def test_empty_lock_and_invalid_dependency_are_rejected(tmp_path: Path) -> None:
    """Refuse an empty dependency graph and an unparsable runtime declaration."""
    _write_fixture(tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        """[project]
dependencies = ["!!!"]
[project.optional-dependencies]
all = []
""",
        encoding="utf-8",
    )
    (tmp_path / LOCK_RELATIVE_PATH).write_text("# empty\n", encoding="utf-8")
    errors = validate_runtime_sbom(tmp_path).errors
    assert "invalid runtime dependency declaration: '!!!'" in errors
    assert "runtime lock contains no pinned packages" in errors


@pytest.mark.parametrize(
    ("relative_path", "expected"),
    [
        (Path("pyproject.toml"), "cannot read runtime dependencies"),
        (LOCK_RELATIVE_PATH, "cannot read runtime lock"),
        (SBOM_RELATIVE_PATH, "cannot read CycloneDX SBOM"),
    ],
)
def test_missing_inputs_fail_closed(tmp_path: Path, relative_path: Path, expected: str) -> None:
    """Report the missing manifest, hash lock or inventory instead of accepting partial inputs."""
    _write_fixture(tmp_path)
    (tmp_path / relative_path).unlink()
    assert any(expected in error for error in validate_runtime_sbom(tmp_path).errors)


def test_invalid_json_and_non_object_sbom_fail_closed(tmp_path: Path) -> None:
    """Refuse malformed JSON and a top-level array in place of an inventory object."""
    _write_fixture(tmp_path)
    sbom = tmp_path / SBOM_RELATIVE_PATH
    sbom.write_text("{", encoding="utf-8")
    assert "cannot read CycloneDX SBOM" in validate_runtime_sbom(tmp_path).errors[0]
    sbom.write_text("[]", encoding="utf-8")
    errors = validate_runtime_sbom(tmp_path).errors
    assert "CycloneDX document must be an object" in errors


def test_malformed_component_and_dependency_objects_fail_closed(tmp_path: Path) -> None:
    """Distinguish missing, duplicated and ill-typed component identities and dependency edges."""
    document = _sbom()
    document["components"] = [
        None,
        {"name": "alpha", "version": 1},
        _component("alpha", "1.0", "shared", HASH_ALPHA),
        _component("alpha", "1.0", "shared", HASH_ALPHA),
        {**_component("beta", "2.0", "", HASH_BETA), "externalReferences": [None]},
    ]
    document["dependencies"] = [None, {"ref": ""}, {"ref": "shared"}, {"ref": "shared"}]
    document["components"][2]["externalReferences"][0]["hashes"] = [
        None,
        {"alg": "MD5", "content": HASH_ALPHA},
        {"alg": "SHA-256", "content": 123},
        {"alg": "SHA-256", "content": HASH_ALPHA},
    ]
    _write_fixture(tmp_path, sbom=document)
    errors = validate_runtime_sbom(tmp_path).errors
    assert "components[0] must be an object" in errors
    assert "components[0] must have string name and version" in errors
    assert "duplicate SBOM component: alpha" in errors
    assert "duplicate SBOM bom-ref: shared" in errors
    assert "SBOM component has no bom-ref: beta" in errors
    assert "dependencies[0] must be an object" in errors
    assert "dependencies[0] must have a non-empty ref" in errors
    assert "duplicate dependency ref: shared" in errors


def test_non_array_sbom_sections_and_bad_pyproject_fail_closed(tmp_path: Path) -> None:
    """Retain independent manifest and inventory-shape failures in one diagnostic result."""
    _write_fixture(tmp_path, sbom={"metadata": {"tools": {}}})
    (tmp_path / "pyproject.toml").write_text("[project", encoding="utf-8")
    errors = validate_runtime_sbom(tmp_path).errors
    assert any("cannot read runtime dependencies" in error for error in errors)
    assert "metadata.properties must be an array" in errors
    assert "metadata.tools.components must be an array" in errors
    assert "components must be an array" in errors
    assert "dependencies must be an array" in errors


def _write_fake_generators(root: Path, *, uv_version: str = UV_VERSION) -> None:
    binaries = root / ".venv/bin"
    binaries.mkdir(parents=True)
    lock_contents = (
        "# This file was autogenerated by uv via the following command:\n"
        "#    temporary command\n"
        f"alpha==1.0 \\\n    --hash=sha256:{HASH_ALPHA}\n"
        f"beta==2.0 \\\n    --hash=sha256:{HASH_BETA}\n"
    )
    uv_script = f"""#!/usr/bin/env python3
import pathlib
import sys
if sys.argv[1] == "--version":
    print("uv {uv_version} (fixture-platform)")
else:
    output = pathlib.Path(sys.argv[sys.argv.index("--output-file") + 1])
    output.write_text({lock_contents!r}, encoding="utf-8")
"""
    sbom_contents = json.dumps(_sbom(), indent=2) + "\n"
    cyclonedx_script = f"""#!/usr/bin/env python3
import pathlib
import sys
if sys.argv[1] == "--version":
    print("{CYCLONEDX_VERSION}")
else:
    output = pathlib.Path(sys.argv[sys.argv.index("--output-file") + 1])
    output.write_text({sbom_contents!r}, encoding="utf-8")
"""
    for path, contents in (
        (binaries / "uv", uv_script),
        (binaries / "cyclonedx-py", cyclonedx_script),
    ):
        path.write_text(contents, encoding="utf-8")
        path.chmod(0o755)


def test_generation_uses_pinned_local_tools_and_normalises_provenance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Use declared generator fixtures to verify command construction and portable provenance."""
    _write_fixture(tmp_path)
    _write_fake_generators(tmp_path)
    report = generate_runtime_sbom(tmp_path)
    assert report.ok
    lock = (tmp_path / LOCK_RELATIVE_PATH).read_text(encoding="utf-8")
    assert "temporary command" not in lock
    assert f"--python-version 3.14 --output-file {LOCK_RELATIVE_PATH}" in lock
    assert main(["--root", str(tmp_path), "generate"]) == 0
    assert capsys.readouterr().out == "runtime SBOM valid: 2 packages, 2 direct dependencies\n"


def test_generation_rejects_missing_or_wrong_tools(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refuse absent project-local generators and a fixture reporting the wrong resolver version."""
    _write_fixture(tmp_path)
    with pytest.raises(RuntimeError, match="missing project-local generator"):
        generate_runtime_sbom(tmp_path)
    _write_fake_generators(tmp_path, uv_version="0.0.0")
    with pytest.raises(RuntimeError, match=f"must report uv {UV_VERSION}"):
        generate_runtime_sbom(tmp_path)
    assert main(["--root", str(tmp_path), "generate"]) == 1
    assert "runtime SBOM error:" in capsys.readouterr().out


def test_generation_rejects_wrong_cyclonedx_version(tmp_path: Path) -> None:
    """Reject an inventory generator fixture whose reported version violates the declared pin."""
    _write_fixture(tmp_path)
    _write_fake_generators(tmp_path)
    cyclonedx = tmp_path / ".venv/bin/cyclonedx-py"
    cyclonedx.write_text(
        cyclonedx.read_text(encoding="utf-8").replace(
            f'print("{CYCLONEDX_VERSION}")', 'print("0.0.0")'
        ),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match=f"must report {CYCLONEDX_VERSION}"):
        generate_runtime_sbom(tmp_path)


def test_generation_rejects_tool_execution_failure(tmp_path: Path) -> None:
    """Refuse a generator that exits before its version can be verified."""
    _write_fixture(tmp_path)
    _write_fake_generators(tmp_path)
    uv = tmp_path / ".venv/bin/uv"
    uv.write_text("#!/usr/bin/env python3\nraise SystemExit(2)\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="cannot execute"):
        generate_runtime_sbom(tmp_path)


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        ('raise SystemExit("compile stderr")', "compile stderr"),
        ('print("compile stdout")\n    raise SystemExit(2)', "compile stdout"),
    ],
)
def test_generation_rejects_generator_command_failure(
    tmp_path: Path, failure: str, expected: str
) -> None:
    """Retain a failing fixture generator's stderr or stdout when the compile command exits."""
    _write_fixture(tmp_path)
    _write_fake_generators(tmp_path)
    uv = tmp_path / ".venv/bin/uv"
    contents = uv.read_text(encoding="utf-8")
    contents = contents.replace(
        'output = pathlib.Path(sys.argv[sys.argv.index("--output-file") + 1])', failure
    )
    uv.write_text(contents, encoding="utf-8")
    with pytest.raises(RuntimeError, match=expected):
        generate_runtime_sbom(tmp_path)


@pytest.mark.parametrize("header", ["", "# wrong provenance\n# command\n"])
def test_generation_rejects_invalid_uv_provenance_header(tmp_path: Path, header: str) -> None:
    """Refuse generated locks lacking the required resolver command provenance."""
    _write_fixture(tmp_path)
    _write_fake_generators(tmp_path)
    uv = tmp_path / ".venv/bin/uv"
    lines = uv.read_text(encoding="utf-8").splitlines()
    lines[-1] = f'    output.write_text({header!r}, encoding="utf-8")'
    uv.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="missing its provenance header"):
        generate_runtime_sbom(tmp_path)


def test_generation_rejects_invalid_generated_sbom(tmp_path: Path) -> None:
    """Validate candidate inventory contents before replacing either committed artifact."""
    _write_fixture(tmp_path)
    _write_fake_generators(tmp_path)
    cyclonedx = tmp_path / ".venv/bin/cyclonedx-py"
    lines = cyclonedx.read_text(encoding="utf-8").splitlines()
    lines[-1] = '    output.write_text("{}", encoding="utf-8")'
    cyclonedx.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="generated runtime SBOM failed validation"):
        generate_runtime_sbom(tmp_path)


def test_check_command_reports_each_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Report every rejected inventory format field and return a failing command status."""
    document = _sbom()
    document["bomFormat"] = "wrong"
    document["specVersion"] = "wrong"
    _write_fixture(tmp_path, sbom=document)
    assert main(["--root", str(tmp_path), "check"]) == 1
    output = capsys.readouterr().out
    assert "runtime SBOM error: SBOM bomFormat must be CycloneDX" in output
    assert "runtime SBOM error: SBOM specVersion must be 1.6" in output


def test_script_entrypoint_runs_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the script's requested inventory check and propagate its actual exit code."""
    _write_fixture(tmp_path)
    script = Path(__file__).parents[2] / "tools/runtime_sbom.py"
    monkeypatch.setattr(sys, "argv", [str(script), "--root", str(tmp_path), "check"])
    with pytest.raises(SystemExit, match="0"):
        runpy.run_path(str(script), run_name="__main__")
