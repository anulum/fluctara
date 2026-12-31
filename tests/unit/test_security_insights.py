# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The Security Insights record has the 2.2.0 form and says only what the repository does

"""SECURITY-INSIGHTS.yml has the OpenSSF Security Insights 2.2.0 form, and every claim in it holds.

The form is the one ``spec/schema.cue`` of ``ossf/security-insights`` v2.2.0 defines. Its
definitions are closed, so a key the schema does not name is an error, as it is for ``cue vet``.
The claims are held to the repository: each document link names a tracked file, the licence and
the links agree with ``pyproject.toml`` and ``CITATION.cff``, there is no automated release
pipeline to claim, and each listed tool runs where its ``integration`` flags say: on push or
schedule (``ci``) and on manual dispatch (``adhoc``).
"""

from __future__ import annotations

import datetime as dt
import re
import subprocess
import tomllib
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parents[2]
RECORD = ROOT / "SECURITY-INSIGHTS.yml"
WORKFLOWS = ROOT / ".github" / "workflows"
BLOB = "https://github.com/anulum/fluctara/blob/main/"
RAW = "https://raw.githubusercontent.com/anulum/fluctara/main/"
URL = re.compile(r"^https?://\S+$")
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
VERSION = re.compile(r"^[1-9]+\.[0-9]+\.[0-9]+$")
STATUSES = {
    "active",
    "abandoned",
    "concept",
    "inactive",
    "moved",
    "suspended",
    "unsupported",
    "WIP",
}
TOOL_TYPES = {"fuzzing", "container", "secret", "SCA", "SAST", "other"}

PUBLIC_ONLY = "toJSON(github.event.repository.private) == 'false'"
# Each job must actually invoke its scanner. Step names and installation commands
# alone are insufficient evidence for a security claim.
COMMANDS = {
    "pip-audit": (
        "security-python",
        "pip-audit --disable-pip --no-deps --require-hashes "
        "--ignore-vuln GHSA-rr9w-vmjp-9cg9 --ignore-vuln GHSA-4cv5-8hf8-jcq6 "
        '--ignore-vuln GHSA-36vg-4xc4-c286 --ignore-vuln GHSA-m93g-h9gg-h869 -r "$lock"',
    ),
    "Bandit": ("security-python", "bandit -r src --severity-level medium"),
    "cargo-audit": ("security-rust", "cd fluctara-rs && cargo audit"),
    "cargo-deny": ("rust-dependency-policy", "cargo deny --locked check"),
    "OSV-Scanner": (
        "osv-scan",
        '"$RUNNER_TEMP/osv-bin/osv-scanner" scan source --config osv-scanner.toml -r .',
    ),
    "Semgrep": ("semgrep", 'python tools/check_semgrep.py "$RUNNER_TEMP/semgrep.json"'),
    "Gitleaks": (
        "secret-scan",
        '"$RUNNER_TEMP/gitleaks-bin/gitleaks" git --no-banner --redact '
        "--exit-code 1 --config .gitleaks.toml .",
    ),
}
PUBLIC_JOBS = {
    "CodeQL": "codeql",
    "GitHub Dependency Review": "dependency-review",
    "Trivy": "runtime-image",
}


def _record() -> dict[str, Any]:
    """Return the parsed Security Insights record.

    Returns
    -------
    dict of str to Any
        The record.
    """
    data = yaml.safe_load(RECORD.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _closed(
    obj: Any, where: str, required: AbstractSet[str], optional: AbstractSet[str] = frozenset()
) -> dict[str, Any]:
    """Check one closed schema object: every required key present and no key the schema lacks.

    Parameters
    ----------
    obj : Any
        The value to check.
    where : str
        Its path in the record, for the failure message.
    required : collections.abc.Set of str
        Keys the schema requires.
    optional : collections.abc.Set of str
        Keys the schema allows besides the required ones.

    Returns
    -------
    dict of str to Any
        The checked mapping.
    """
    assert isinstance(obj, dict), where
    assert required <= set(obj), (where, sorted(required - set(obj)))
    assert set(obj) <= required | optional, (where, sorted(set(obj) - required - optional))
    return obj


def _url(value: Any, where: str) -> None:
    """Check a ``#URL`` value.

    Parameters
    ----------
    value : Any
        The value.
    where : str
        Its path in the record.
    """
    assert isinstance(value, str) and URL.match(value), (where, value)


def _date(value: Any, where: str) -> None:
    """Check a ``#Date`` value: an ISO calendar date that is not in the future.

    Parameters
    ----------
    value : Any
        The value.
    where : str
        Its path in the record.
    """
    assert isinstance(value, str), where
    assert dt.date.fromisoformat(value) <= dt.datetime.now(dt.UTC).date(), (where, value)


def _contact(obj: Any, where: str) -> None:
    """Check a ``#Contact`` object.

    Parameters
    ----------
    obj : Any
        The value.
    where : str
        Its path in the record.
    """
    contact = _closed(obj, where, {"name", "primary"}, {"affiliation", "email", "social"})
    assert isinstance(contact["name"], str) and isinstance(contact["primary"], bool), where
    if "email" in contact:
        assert EMAIL.match(contact["email"]), where
    if "social" in contact:
        assert isinstance(contact["social"], str), where


def _license(obj: Any, where: str) -> None:
    """Check a ``#License`` object.

    Parameters
    ----------
    obj : Any
        The value.
    where : str
        Its path in the record.
    """
    lic = _closed(obj, where, {"url", "expression"})
    _url(lic["url"], f"{where}.url")
    assert isinstance(lic["expression"], str), where


def _documentation(obj: Any, where: str, keys: set[str]) -> None:
    """Check a documentation object: optional URL fields only.

    Parameters
    ----------
    obj : Any
        The value.
    where : str
        Its path in the record.
    keys : set of str
        The URL fields the schema allows.
    """
    for key, value in _closed(obj, where, set(), keys).items():
        _url(value, f"{where}.{key}")


def _tool(obj: Any, where: str) -> None:
    """Check a ``#SecurityTool`` object.

    Parameters
    ----------
    obj : Any
        The value.
    where : str
        Its path in the record.
    """
    tool = _closed(
        obj, where, {"name", "type", "rulesets", "integration", "results"}, {"version", "comment"}
    )
    assert tool["type"] in TOOL_TYPES, where
    assert isinstance(tool["rulesets"], list) and all(
        isinstance(r, str) for r in tool["rulesets"]
    ), where
    flags = _closed(tool["integration"], f"{where}.integration", {"adhoc", "ci", "release"})
    assert all(isinstance(v, bool) for v in flags.values()), where
    _closed(tool["results"], f"{where}.results", set(), {"adhoc", "ci", "release"})


def test_the_record_has_the_security_insights_2_2_0_form() -> None:
    """Every object has its required keys, no unknown key, and values of the schema's types."""
    record = _closed(_record(), "record", {"header"}, {"project", "repository"})
    header = _closed(
        record["header"],
        "header",
        {"last-reviewed", "last-updated", "schema-version", "url"},
        {"comment", "project-si-source"},
    )
    assert VERSION.match(header["schema-version"]) and header["schema-version"] == "2.2.0"
    _date(header["last-reviewed"], "header.last-reviewed")
    _date(header["last-updated"], "header.last-updated")
    _url(header["url"], "header.url")

    project = _closed(
        record["project"],
        "project",
        {"name", "administrators", "repositories", "vulnerability-reporting"},
        {"homepage", "roadmap", "funding", "steward", "documentation"},
    )
    for key in ("homepage", "roadmap", "funding"):
        if key in project:
            _url(project[key], f"project.{key}")
    assert project["administrators"], "At least one administrator."
    for i, admin in enumerate(project["administrators"]):
        _contact(admin, f"project.administrators[{i}]")
    assert project["repositories"], "At least one repository."
    for i, repo in enumerate(project["repositories"]):
        _url(
            _closed(repo, f"project.repositories[{i}]", {"name", "comment", "url"})["url"],
            "repositories.url",
        )
    vuln = _closed(
        project["vulnerability-reporting"],
        "project.vulnerability-reporting",
        {"reports-accepted", "bug-bounty-available"},
        {
            "bug-bounty-program",
            "contact",
            "comment",
            "policy",
            "pgp-key",
            "in-scope",
            "out-of-scope",
        },
    )
    assert isinstance(vuln["reports-accepted"], bool) and isinstance(
        vuln["bug-bounty-available"], bool
    )
    if "contact" in vuln:
        _contact(vuln["contact"], "project.vulnerability-reporting.contact")
    if "policy" in vuln:
        _url(vuln["policy"], "project.vulnerability-reporting.policy")
    _documentation(
        project.get("documentation", {}),
        "project.documentation",
        {
            "design",
            "detailed-guide",
            "code-of-conduct",
            "quickstart-guide",
            "release-process",
            "support-policy",
            "signature-verification",
        },
    )

    repository = _closed(
        record["repository"],
        "repository",
        {
            "status",
            "url",
            "accepts-change-request",
            "accepts-automated-change-request",
            "core-team",
            "license",
            "security",
        },
        {"bug-fixes-only", "no-third-party-packages", "documentation", "release"},
    )
    assert repository["status"] in STATUSES
    _url(repository["url"], "repository.url")
    assert isinstance(repository["accepts-change-request"], bool)
    assert isinstance(repository["accepts-automated-change-request"], bool)
    assert repository["core-team"], "At least one core-team member."
    for i, member in enumerate(repository["core-team"]):
        _contact(member, f"repository.core-team[{i}]")
    _license(repository["license"], "repository.license")
    _documentation(
        repository.get("documentation", {}),
        "repository.documentation",
        {
            "contributing-guide",
            "dependency-management-policy",
            "governance",
            "review-policy",
            "security-policy",
        },
    )
    security = _closed(
        repository["security"], "repository.security", {"assessments"}, {"champions", "tools"}
    )
    assessments = _closed(
        security["assessments"], "repository.security.assessments", {"self"}, {"third-party"}
    )
    _closed(assessments["self"], "assessments.self", {"comment"}, {"name", "evidence", "date"})
    for i, tool in enumerate(security.get("tools", [])):
        _tool(tool, f"repository.security.tools[{i}]")
    release = _closed(
        repository["release"],
        "repository.release",
        {"automated-pipeline", "distribution-points"},
        {"changelog", "license", "attestations"},
    )
    assert isinstance(release["automated-pipeline"], bool)
    assert release["distribution-points"], "At least one distribution point."
    for i, point in enumerate(release["distribution-points"]):
        _closed(point, f"repository.release.distribution-points[{i}]", {"uri", "comment"})
    _url(release["changelog"], "repository.release.changelog")
    _license(release["license"], "repository.release.license")


def _urls(value: Any) -> list[str]:
    """Return every string in a nested record value that looks like a URL.

    Parameters
    ----------
    value : Any
        A record value.

    Returns
    -------
    list of str
        The URLs, in document order.
    """
    if isinstance(value, dict):
        return [url for item in value.values() for url in _urls(item)]
    if isinstance(value, list):
        return [url for item in value for url in _urls(item)]
    return [value] if isinstance(value, str) and URL.match(value) else []


def test_every_repository_link_names_a_tracked_file() -> None:
    """A link into this repository's main branch names a file Git tracks.

    So the record cannot point at nothing.
    """
    tracked = set(
        subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True)
        .stdout.decode("utf-8")
        .split("\0")
    )
    links = [url for url in _urls(_record()) if url.startswith((BLOB, RAW))]
    assert links, "The record links the repository's own documents."
    for url in links:
        path = url.removeprefix(BLOB).removeprefix(RAW)
        assert path in tracked, url


def test_the_record_agrees_with_the_package_and_citation_metadata() -> None:
    """Licence, repository and homepage are those of ``pyproject.toml`` and ``CITATION.cff``."""
    record = _record()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text(encoding="utf-8"))
    repository = record["repository"]
    assert repository["license"]["expression"] == project["license"] == citation["license"]
    assert repository["release"]["license"] == repository["license"]
    listed = record["project"]["repositories"][0]["url"]
    assert repository["url"] == citation["repository-code"] == listed
    assert record["project"]["homepage"] == citation["url"]


def test_no_automated_release_pipeline_is_claimed() -> None:
    """Releases are made by hand: no pipeline, no registry, and no workflow that publishes."""
    release = _record()["repository"]["release"]
    assert release["automated-pipeline"] is False
    assert [point["uri"] for point in release["distribution-points"]] == [
        "https://github.com/anulum/fluctara/releases"
    ]
    assert not any((WORKFLOWS / name).exists() for name in ("release.yml", "publish.yml"))


def _workflow(name: str) -> dict[str, Any]:
    """Read workflow structure while preserving the YAML key named on."""
    result: dict[str, Any] = yaml.load(
        (WORKFLOWS / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    return result


def _commands(step: dict[str, str]) -> list[str]:
    """Return the lines of a step, with a line that ends with a backslash joined to the next."""
    return re.sub(r"\s*\\\n\s*", " ", step.get("run", "")).splitlines()


def _assert_inventory(tools: list[dict[str, Any]], jobs: dict[str, Any]) -> None:
    """Match each unique record to the visibility and command of its deployed job."""
    indexed = {tool["name"]: tool for tool in tools}
    assert len(indexed) == len(tools), "duplicate tool"
    assert set(indexed) == COMMANDS.keys() | PUBLIC_JOBS.keys(), "tool inventory"
    expected_jobs = {job for job, _ in COMMANDS.values()} | set(PUBLIC_JOBS.values())
    assert set(jobs) == expected_jobs, "unaccounted security job"
    assert indexed["cargo-deny"]["rulesets"] == ["fluctara-rs/deny.toml"]
    assert indexed["Trivy"]["rulesets"] == ["HIGH", "CRITICAL"]
    assert indexed["GitHub Dependency Review"]["rulesets"] == ["runtime", "development", "unknown"]
    for name, tool in indexed.items():
        public = name in PUBLIC_JOBS
        job = jobs[PUBLIC_JOBS[name] if public else COMMANDS[name][0]]
        assert job.get("if") == (PUBLIC_ONLY if public else None), name
        assert tool["comment"].startswith("Public repositories only.") == public, name
        assert tool["integration"] == {"ci": True, "adhoc": name == "Trivy", "release": False}
    for name, (job, command) in COMMANDS.items():
        assert any(
            command in map(str.strip, _commands(step)) and "if" not in step
            for step in jobs[job]["steps"]
        ), name


def _security_jobs() -> dict[str, Any]:
    """Verify the actual CI caller and the separate runtime image triggers."""
    ci = _workflow("ci.yml")
    assert set(ci["on"]) == {"push", "pull_request"}
    assert ci["jobs"]["security"]["uses"] == "./.github/workflows/ci-security.yml"
    assert "if" not in ci["jobs"]["security"]
    callers = {
        path.name
        for path in WORKFLOWS.glob("*.yml")
        for job in _workflow(path.name)["jobs"].values()
        if job.get("uses") == "./.github/workflows/ci-security.yml"
    }
    assert callers == {"ci.yml"}
    reusable = _workflow("ci-security.yml")
    assert set(reusable["on"]) == {"workflow_call"}
    image = _workflow("image-security.yml")
    assert set(image["on"]) == {"push", "workflow_dispatch"}
    assert image["on"]["push"] == {"branches": ["main"], "tags": ["v*"]}
    return {**reusable["jobs"], **image["jobs"]}


def test_security_inventory_matches_executed_jobs() -> None:
    """Verify the language matrix, comparison events and runtime image policy."""
    jobs = _security_jobs()
    tools = _record()["repository"]["security"]["tools"]
    _assert_inventory(tools, jobs)
    assert any(
        step.get("working-directory") == "fluctara-rs"
        and step.get("run") == "cargo deny --locked check"
        for step in jobs["rust-dependency-policy"]["steps"]
    )
    scanner = jobs["codeql"]
    assert {row["language"] for row in scanner["strategy"]["matrix"]["include"]} == {
        "python",
        "rust",
        "actions",
    }
    actions = {
        step["uses"].partition("@")[0]: step
        for step in scanner["steps"]
        if "uses" in step and "if" not in step
    }
    assert actions["github/codeql-action/init"]["with"]["languages"] == "${{ matrix.language }}"
    assert "github/codeql-action/analyze" in actions
    reviews = [
        step
        for step in jobs["dependency-review"]["steps"]
        if step.get("uses", "").startswith("actions/dependency-review-action@")
    ]
    assert {step["if"] for step in reviews} == {
        "github.event_name == 'pull_request'",
        "github.event_name == 'push' && github.event.created == false",
    }
    for step in reviews:
        assert step["with"]["fail-on-scopes"] == "runtime, development, unknown"
        if "'push'" in step["if"]:
            assert step["with"]["base-ref"] == "${{ github.event.before }}"
            assert step["with"]["head-ref"] == "${{ github.sha }}"
    commands = [
        step["run"]
        for step in jobs["runtime-image"]["steps"]
        if step.get("run", "").startswith("trivy ") and "if" not in step
    ]
    assert any("--scanners vuln --format cyclonedx" in command for command in commands)
    assert any(
        '--ignore-unfixed --severity HIGH,CRITICAL --exit-code 1 "$IMAGE"' in command
        for command in commands
    )
    policy = ROOT / "fluctara-rs/deny.toml"
    assert {"licenses", "bans", "sources", "advisories"} <= tomllib.loads(policy.read_text()).keys()


def test_reject_inaccurate_inventory_and_disabled_scanners() -> None:
    """Reject omissions, inventions and workflow drift against the checked-in records."""
    tools = _record()["repository"]["security"]["tools"]
    jobs = _security_jobs()
    with pytest.raises(AssertionError, match="tool inventory"):
        _assert_inventory([tool for tool in tools if tool["name"] != "Trivy"], jobs)
    with pytest.raises(AssertionError, match="tool inventory"):
        _assert_inventory([*tools, {"name": "invented"}], jobs)
    with pytest.raises(AssertionError, match="duplicate"):
        _assert_inventory([*tools, tools[0]], jobs)
    with pytest.raises(AssertionError, match="unaccounted security job"):
        _assert_inventory(tools, {**jobs, "extra-scanner": {}})
    jobs["codeql"].pop("if")
    with pytest.raises(AssertionError, match="CodeQL"):
        _assert_inventory(tools, jobs)
    jobs = _security_jobs()
    jobs["rust-dependency-policy"]["steps"] = [{"run": "# cargo deny --locked check"}]
    with pytest.raises(AssertionError, match="cargo-deny"):
        _assert_inventory(tools, jobs)
