# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Container image build contract
"""Pin the container build to what its qualification proved.

CI does not build the image, so these checks hold the Dockerfile to the steps a
qualification build on real hardware showed to work: the native engine wheel is
built for the runtime's own interpreter from the locked crate graph, the runtime
installs the hash-pinned dependency set the runtime SBOM describes, no step hides a
failure, and the build context keeps every file the runtime reads.
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
RUNTIME_LOCK = "docs/trust/sbom/requirements-runtime-py3.12.txt"


def _stages() -> list[str]:
    """Return the Dockerfile's build stages, each starting at its FROM line."""
    return ["FROM " + part for part in re.split(r"^FROM ", DOCKERFILE, flags=re.M)[1:]]


def _instructions(stage: str) -> list[str]:
    """Return a stage's instructions with line continuations joined."""
    joined = re.sub(r"\\\n\s*", " ", stage)
    return [
        " ".join(line.split())
        for line in joined.splitlines()
        if line.strip() and not line.startswith("#")
    ]


def _ignored(path: str) -> bool:
    """Whether ``.dockerignore`` drops ``path`` from the build context."""
    patterns = [
        line.strip().rstrip("/")
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    parts = path.split("/")
    prefixes = ["/".join(parts[: index + 1]) for index in range(len(parts))]
    for pattern in patterns:
        if pattern.startswith("**/"):
            tail = pattern[3:]
            if any(fnmatch.fnmatch(part, tail) for part in parts):
                return True
        elif any(fnmatch.fnmatch(prefix, pattern) for prefix in prefixes):
            return True
    return False


def test_the_build_has_three_stages_and_the_wheel_builder_uses_the_runtime_python() -> None:
    """Toolchain, wheel builder, runtime: the wheel is built on the runtime's Python image."""
    stages = _stages()
    assert [stage.splitlines()[0] for stage in stages] == [
        "FROM rust:1.98.1-slim AS rust-toolchain",
        "FROM python:3.12.14-slim AS wheel-builder",
        "FROM python:3.12.14-slim",
    ]


def test_no_build_step_hides_a_failure() -> None:
    """No build instruction swallows an exit status; only the health check may report one."""
    for stage in _stages():
        for instruction in _instructions(stage):
            if instruction.startswith("HEALTHCHECK"):
                continue
            assert "|| true" not in instruction, instruction
            assert "2>/dev/null" not in instruction, instruction
            assert "||" not in instruction, instruction


def test_the_engine_wheel_is_built_for_the_runtime_interpreter_from_the_locked_graph() -> None:
    """maturin builds the extension crate from Cargo.lock for CPython 3.12."""
    builder = " ".join(_instructions(_stages()[1]))
    assert "pip install --no-cache-dir maturin==1.15.0" in builder
    assert (
        "maturin build --release --locked "
        "--manifest-path fluctara-rs/crates/fluctara-python/Cargo.toml "
        "--interpreter python3.12 --out /wheels"
    ) in builder
    assert "COPY --from=rust-toolchain /usr/local/rustup /usr/local/rustup" in builder


def test_the_runtime_installs_the_hash_pinned_set_the_runtime_sbom_describes() -> None:
    """Dependencies come only from the hash-pinned runtime lock; the engine must import at build."""
    runtime = _instructions(_stages()[2])
    installs = [instruction for instruction in runtime if "pip install" in instruction]
    assert installs == [
        "RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-runtime.txt "
        "&& rm /tmp/requirements-runtime.txt",
        "RUN pip install --no-cache-dir --no-deps -e .",
        "RUN pip install --no-cache-dir --no-deps /tmp/wheels/*.whl && rm -rf /tmp/wheels "
        '&& python -c "import fluctara_engine"',
    ]
    assert f"COPY {RUNTIME_LOCK} /tmp/requirements-runtime.txt" in runtime
    assert (ROOT / RUNTIME_LOCK).is_file()


def test_ffmpeg_ships_for_studio_exports_and_the_service_runs_unprivileged() -> None:
    """FFmpeg is installed for Studio exports and the service starts as the unprivileged user."""
    runtime = _instructions(_stages()[2])
    assert any("apt-get install -y --no-install-recommends ffmpeg" in line for line in runtime)
    assert runtime[-2:] == ["USER fluctara", 'CMD ["sh", "/app/deploy/container-start.sh"]']


def test_the_container_migrates_before_it_serves() -> None:
    """The start script migrates the ORM database and only then replaces itself with the server."""
    script = (ROOT / "deploy" / "container-start.sh").read_text(encoding="utf-8")
    commands = [line for line in script.splitlines() if line and not line.startswith("#")]
    assert commands == [
        "set -eu",
        "cd /app",
        "alembic upgrade head",
        "exec uvicorn fluctara.server:create_app --factory --host 0.0.0.0 --port 8000",
    ]


def _image_environment() -> dict[str, str]:
    """Return the runtime stage's ENV settings."""
    settings: dict[str, str] = {}
    for instruction in _instructions(_stages()[2]):
        if instruction.startswith("ENV "):
            settings.update(re.findall(r"(\w+)=(\S+)", instruction))
    return settings


def test_every_store_lives_in_the_data_volume_under_production_names() -> None:
    """The image sets each store path production's environment template sets, in /data."""
    template = (ROOT / "deploy" / "setup.sh").read_text(encoding="utf-8")
    production = dict(re.findall(r"^(FLUCTARA_\w*DB_(?:PATH|URL))=(\S+)$", template, flags=re.M))
    assert "FLUCTARA_DB_URL" in production
    assert "FLUCTARA_AUTH_DB_PATH" in production
    image = _image_environment()
    for name, value in production.items():
        assert image[name] == value.replace("$2", "/data"), name
    assert image["FLUCTARA_MAIL_TRANSPORT"] == "sink"
    assert image["FLUCTARA_MAIL_ALLOW_REAL_SEND"] == "false"


@pytest.mark.parametrize(
    "path",
    [
        RUNTIME_LOCK,
        "privacy/profile_field_taxonomy_v1.json",
        "src/fluctara/__init__.py",
        "fluctara-rs/Cargo.lock",
        "fluctara-rs/crates/fluctara-python/pyproject.toml",
        "pyproject.toml",
    ],
)
def test_the_build_context_keeps_what_the_build_and_runtime_read(path: str) -> None:
    """Files the build and the runtime read stay in the build context."""
    assert (ROOT / path).is_file()
    assert not _ignored(path)


@pytest.mark.parametrize(
    "path",
    [
        ".git/HEAD",
        ".venv/bin/python",
        "fluctara-rs/target/release/libfluctara_engine.so",
        "src/fluctara/__pycache__/server.cpython-312.pyc",
        "fluctara.db",
    ],
)
def test_the_build_context_drops_local_environments_and_build_output(path: str) -> None:
    """Local environments, build output, caches and databases stay out of the build context."""
    assert _ignored(path)
