# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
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
RUNTIME_LOCK = "docs/trust/sbom/requirements-runtime-py3.14.txt"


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
    ignored = False
    for entry in patterns:
        pattern = entry.removeprefix("!")
        if pattern.startswith("**/"):
            matches = any(fnmatch.fnmatch(part, pattern[3:]) for part in parts)
        else:
            matches = any(fnmatch.fnmatch(prefix, pattern) for prefix in prefixes)
        if matches:
            ignored = not entry.startswith("!")
    return ignored


def test_the_build_has_three_stages_and_the_wheel_builder_uses_the_runtime_python() -> None:
    """Toolchain, wheel builder, runtime: the wheel is built on the runtime's Python image."""
    toolchain, builder, runtime = (stage.splitlines()[0] for stage in _stages())
    digest = "@sha256:[0-9a-f]{64}"
    assert re.fullmatch(f"FROM rust:1\\.101\\.0-slim{digest} AS rust-toolchain", toolchain)
    assert re.fullmatch(f"FROM python:3\\.14\\.11-slim{digest}", runtime)
    assert builder == f"{runtime} AS wheel-builder"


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
    """maturin builds the extension crate from Cargo.lock for CPython 3.14."""
    builder = " ".join(_instructions(_stages()[1]))
    lock = "requirements/ci/requirements-ci-python-matrix-builder.txt"
    assert f"COPY {lock} /tmp/requirements-builder.txt" in builder
    assert "pip install --no-cache-dir --require-hashes -r /tmp/requirements-builder.txt" in builder
    assert "maturin==1.17.3 " in (ROOT / lock).read_text(encoding="utf-8")
    assert (
        "maturin build --release --locked "
        "--manifest-path fluctara-rs/crates/fluctara-python/Cargo.toml "
        "--interpreter python3.14 --out /wheels"
    ) in builder
    assert "COPY --from=rust-toolchain /usr/local/rustup /usr/local/rustup" in builder


def test_the_runtime_installs_the_hash_pinned_set_the_runtime_sbom_describes() -> None:
    """Dependencies come only from the hash-pinned runtime lock; the engine must import at build."""
    runtime = _instructions(_stages()[2])
    installs = [instruction for instruction in runtime if "pip install" in instruction]
    assert installs == [
        "RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-runtime.txt "
        "&& rm /tmp/requirements-runtime.txt",
        "RUN chmod -R a+rX,go-w /app && pip install --no-cache-dir --no-deps -e .",
        "RUN pip install --no-cache-dir --no-deps /tmp/wheels/*.whl && rm -rf /tmp/wheels "
        '&& python -c "import fluctara_engine"',
    ]
    assert [step for step in runtime if step.startswith("COPY ")] == [
        f"COPY {RUNTIME_LOCK} /tmp/requirements-runtime.txt",
        "COPY alembic.ini LICENSE README.md pyproject.toml ./",
        "COPY src/ ./src/",
        "COPY docs/site/js/sensory-*-data.js ./docs/site/js/",
        "COPY privacy/profile_field_taxonomy_v1.json ./privacy/",
        "COPY deploy/container-start.sh ./deploy/",
        "COPY --from=wheel-builder /wheels/ /tmp/wheels/",
    ]
    assert (ROOT / RUNTIME_LOCK).is_file()


def test_the_runtime_ships_without_pip_after_its_last_install() -> None:
    """pip and its vendored libraries are removed once the runtime image is installed."""
    runtime = _instructions(_stages()[2])
    removal = 'RUN python -m pip uninstall --yes pip && ! python -c "import pip"'
    assert removal in runtime
    last_install = max(i for i, step in enumerate(runtime) if "pip install" in step)
    assert runtime.index(removal) > last_install


def test_ffmpeg_ships_for_studio_exports_and_the_service_runs_unprivileged() -> None:
    """FFmpeg is installed for Studio exports and the service starts as the unprivileged user.

    The user has a fixed numeric identity, and ``USER`` names it by number, so it resolves
    without the image's passwd file. 999:999 is what ``useradd -r`` assigned in earlier
    images, so an existing ``/data`` volume keeps its owner.
    """
    runtime = _instructions(_stages()[2])
    assert any("apt-get install -y --no-install-recommends ffmpeg=" in line for line in runtime)
    user = "RUN groupadd -r -g 999 fluctara && useradd -r -u 999 -g fluctara fluctara"
    assert user in runtime
    assert runtime[-2:] == ["USER 999:999", 'CMD ["sh", "/app/deploy/container-start.sh"]']


def test_every_debian_package_is_installed_at_a_pinned_version() -> None:
    """Each ``apt-get install`` names its packages as ``name=version`` (hadolint DL3008).

    A rebuild then installs the packages the qualification build used, or fails loudly
    once a Debian point release has removed a pinned version from the archive.
    """
    installs = [
        instruction
        for stage in _stages()
        for instruction in _instructions(stage)
        if "apt-get install" in instruction
    ]
    assert len(installs) == 2
    for instruction in installs:
        command = instruction.split("apt-get install", 1)[1].split("&&", 1)[0].split()
        packages = [word for word in command if not word.startswith("-")]
        assert packages, instruction
        for package in packages:
            assert re.fullmatch(r"[a-z0-9][a-z0-9+.-]*=[0-9][A-Za-z0-9.+:~-]*", package), package


def test_the_health_check_runs_in_exec_form() -> None:
    """The health check is an exec-form command (hadolint DL3025); an unready service fails it."""
    runtime = _instructions(_stages()[2])
    (check,) = [instruction for instruction in runtime if instruction.startswith("HEALTHCHECK")]
    assert check.endswith(
        """CMD ["python", "-c", "import urllib.request; """
        """urllib.request.urlopen('http://localhost:8000/ready')"]"""
    )


def test_the_container_migrates_before_it_serves() -> None:
    """The start script migrates the ORM database and only then replaces itself with the server."""
    script = (ROOT / "deploy" / "container-start.sh").read_text(encoding="utf-8")
    commands = _instructions(script)
    assert commands == [
        "set -eu",
        "cd /app",
        "alembic upgrade head",
        "exec uvicorn fluctara.server:create_app --factory --host 0.0.0.0 --port 8000 "
        '--proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1,::1}" '
        "--timeout-keep-alive 130 --ws-max-size 8388608",
    ]


def test_container_healthchecks_use_dependency_readiness() -> None:
    """Both healthcheck entry points reject an unavailable service dependency."""
    runtime = _instructions(_stages()[2])
    probe = next(step for step in runtime if step.startswith("HEALTHCHECK "))
    assert "http://localhost:8000/ready" in probe
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "httpx.get('http://localhost:8000/ready').raise_for_status()" in compose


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
    assert image["FLUCTARA_PRODUCTION"] == "true"
    assert image["FLUCTARA_MAIL_TRANSPORT"] == "sink"
    assert image["FLUCTARA_MAIL_ALLOW_REAL_SEND"] == "false"


@pytest.mark.parametrize(
    "path",
    [
        RUNTIME_LOCK,
        "alembic.ini",
        "deploy/container-start.sh",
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
        ".env.local",
        "src/.env",
        "docs/internal/TODO.md",
        "docs/trust/sbom/optional-evidence.json",
        "deploy/fluctara.env",
        "tests/unit/test_container_image.py",
        "ccw_export.db-wal",
        "src/fluctara/session.sqlite3",
        "archive/backup.tar",
        "build/lib/fluctara/__init__.py",
        "dist/fluctara-0.2.0-py3-none-any.whl",
        "fluctara.db",
    ],
)
def test_the_build_context_excludes_unlisted_files_and_local_artifacts(path: str) -> None:
    """Local environments, build output, caches and databases stay out of the build context."""
    assert _ignored(path)
