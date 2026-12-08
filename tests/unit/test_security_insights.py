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

#: Where each listed tool runs: the workflow file that invokes it and the text that shows the
#: invocation.
TOOL_EVIDENCE: dict[str, tuple[str, str]] = {
    "pip-audit": ("ci-security.yml", "pip-audit --disable-pip --no-deps --require-hashes"),
    "Bandit": ("ci-security.yml", "bandit -r src --severity-level medium"),
    "cargo-audit": ("ci-security.yml", "cargo audit"),
    "OSV-Scanner": ("ci-security.yml", 'osv-scanner" scan source --config osv-scanner.toml -r .'),
    "Gitleaks": (
        "ci-security.yml",
        'gitleaks" git --no-banner --redact --exit-code 1 --config .gitleaks.toml',
    ),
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
    assert repository["license"]["expression"] == project["license"]["text"] == citation["license"]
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


def _workflow(name: str) -> str:
    """Return a workflow's text.

    Parameters
    ----------
    name : str
        The workflow file name.

    Returns
    -------
    str
        Its text.
    """
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _triggers(text: str) -> set[str]:
    """Return the events of a workflow that run it outside a pull request.

    Parameters
    ----------
    text : str
        The workflow text.

    Returns
    -------
    set of str
        The subset of ``push``, ``schedule`` and ``workflow_dispatch`` the workflow declares.
    """
    document = yaml.safe_load(text)
    on = document.get("on", document.get(True)) or {}
    return {event for event in ("push", "schedule", "workflow_dispatch") if event in on}


@pytest.mark.parametrize("name", sorted(TOOL_EVIDENCE))
def test_each_tool_runs_where_its_integration_flags_say(name: str) -> None:
    """Each integration flag is true exactly where the tool runs.

    A reusable workflow runs when a caller does, so the events are the callers'. ``ci`` holds
    when a push or scheduled caller runs the tool, ``adhoc`` when a dispatchable one does;
    ``release`` stays false because no release workflow exists.

    Parameters
    ----------
    name : str
        The tool's name in the record.
    """
    tools = {tool["name"]: tool for tool in _record()["repository"]["security"]["tools"]}
    assert set(tools) == set(TOOL_EVIDENCE)
    target, marker = TOOL_EVIDENCE[name]
    assert marker in _workflow(target), (name, target)
    workflows = sorted(path.name for path in WORKFLOWS.glob("*.yml"))
    callers = [wf for wf in workflows if f"uses: ./.github/workflows/{target}" in _workflow(wf)]
    callers += [target] if _triggers(_workflow(target)) else []
    assert callers, name
    events = set().union(*(_triggers(_workflow(wf)) for wf in callers))
    flags = tools[name]["integration"]
    assert flags["ci"] == bool(events & {"push", "schedule"}), (name, callers, events)
    assert flags["adhoc"] == ("workflow_dispatch" in events), (name, callers, events)
    assert flags["release"] is False, name
