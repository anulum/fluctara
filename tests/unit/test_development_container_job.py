# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The development container is built and used in CI as an editor uses it
"""Hold the development-container CI job to the container the repository ships.

The job must build the image from ``.devcontainer``, run the post-create command
that ``devcontainer.json`` declares, as the non-root user the Dockerfile creates,
and then run the environment checks that CONTRIBUTING.md tells a developer to run.
If any of those three drift apart, the job would qualify a different environment
from the one people open.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "ci-unit-quality.yml"


def _job_steps() -> list[dict[str, object]]:
    """Return the steps of the development-container job."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps: list[dict[str, object]] = workflow["jobs"]["development-container"]["steps"]
    return steps


def _run_lines() -> str:
    """Return every ``run`` command of the job, folded into one string."""
    return "\n".join(" ".join(str(step["run"]).split()) for step in _job_steps() if "run" in step)


def _container_uid() -> str:
    """Return the uid the Dockerfile gives the user that devcontainer.json names."""
    config = json.loads((ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))
    dockerfile = (ROOT / ".devcontainer" / "Dockerfile").read_text(encoding="utf-8")
    user = config["remoteUser"]
    created = re.search(rf"useradd --uid (\d+) .*\b{re.escape(user)}\b", dockerfile)
    assert created is not None, user
    assert f"USER {created.group(1)}:" in dockerfile
    return created.group(1)


def test_the_job_builds_the_shipped_container() -> None:
    """The image comes from the .devcontainer build context, with fresh base images."""
    assert "docker build --pull --tag fluctara-devcontainer .devcontainer" in _run_lines()


def test_the_post_create_command_runs_as_the_container_user() -> None:
    """devcontainer.json's post-create command runs as the Dockerfile's user over the checkout."""
    config = json.loads((ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))
    uid = _container_uid()
    runs = _run_lines()
    assert f'sudo chown -R {uid}:{uid} "$GITHUB_WORKSPACE"' in runs
    post_create = " ".join(config["postCreateCommand"])
    assert f"--user {uid}:{uid}" in runs
    assert f"fluctara-devcontainer {post_create}" in runs


def test_the_job_runs_the_checks_contributing_lists() -> None:
    """Every command of the CONTRIBUTING environment check runs inside the container."""
    guide = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    block = guide.split("In a container terminal, run these commands to check the environment.")[1]
    commands = block.split("```bash\n")[1].split("```")[0].strip().splitlines()
    runs = _run_lines()
    assert commands
    for command in commands:
        assert command in runs, command


def test_the_checks_use_the_environment_the_post_create_command_made() -> None:
    """The check step puts the container's virtual environment first, as remoteEnv does."""
    config = json.loads((ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))
    venv = config["remoteEnv"]["VIRTUAL_ENV"].replace("${containerWorkspaceFolder}", "/workspace")
    assert f"--env PATH={venv}/bin:" in _run_lines()
