#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build and verify Python release candidates
set -euo pipefail

if [[ $# -ne 3 ]]; then
  printf 'Usage: bash %s {source|native} PYTHON OUTPUT_DIRECTORY\n' "$0" >&2
  exit 2
fi

mode=$1
python=$2
output=$3
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
mkdir -- "$output"
output=$(cd -- "$output" && pwd)
mkdir -- "$output/dist" "$output/checks" "$output/tmp"
export TMPDIR="$output/tmp" TMP="$output/tmp" TEMP="$output/tmp"
unset PYTHONHOME PYTHONPATH
dist="$output/dist"
checks="$output/checks"
manifest=fluctara-rs/crates/fluctara-python/Cargo.toml

{
  git rev-parse HEAD
  "$python" -VV
  uv --version
  rustc --version
  uname -m
  getconf GNU_LIBC_VERSION
  printf "Runner image %s %s\n" "${ImageOS:-local}" "${ImageVersion:-}"
} > "$checks/environment.txt"

verify_source_install() {
  uv venv --python "$python" "$output/runtime"
  local installed="$output/runtime/bin"
  uv pip sync --python "$installed/python" --require-hashes pylock.toml
  uv pip install --python "$installed/python" --no-deps "$dist"/fluctara-*.whl
  uv pip check --python "$installed/python"
  "$installed/fluctara" --version
  "$installed/python" -I -W error - "$snapshot/docs/site/js" <<'PYTHON'
from contextlib import closing
from importlib.resources import files
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from typing import get_args

from alembic import command
from alembic.config import Config
from fluctara.sensory_atlas import Pack, reference_pack

# Use only the installed package for loading. The staged source is an independent
# byte comparison, so the development fallback cannot conceal a missing asset.
atlas = files("fluctara").joinpath("atlas_data")
for name in get_args(Pack):
    asset = f"sensory-{name}-data.js"
    if atlas.joinpath(asset).read_bytes() != (Path(sys.argv[1]) / asset).read_bytes():
        raise RuntimeError(f"Packaged atlas differs from staged source: {name}")
    print(f"Verified installed anatomy pack {name} ({len(reference_pack(name))} bytes)")

with TemporaryDirectory(prefix="fluctara-migration-") as state:
    database = Path(state) / "release.db"
    config = Config()
    migrations = files("fluctara").joinpath("db", "migrations")
    config.set_main_option("script_location", str(migrations))
    config.attributes["fluctara_explicit_database_url"] = f"sqlite:///{database}"
    initial = "882bcf62f48f"
    command.upgrade(config, initial)
    with closing(sqlite3.connect(database)) as connection:
        version = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'users'"
        ).fetchone()
    if version != (initial,) or table != ("users",):
        raise RuntimeError(f"Unexpected packaged initial schema: {version!r}, {table!r}")
    command.downgrade(config, "base")
    with closing(sqlite3.connect(database)) as connection:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'users'"
        ).fetchone()
    if table is not None:
        raise RuntimeError("The packaged initial downgrade retained the users table")
    command.upgrade(config, "head")
    with closing(sqlite3.connect(database)) as connection:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE name = 'integration_service_keys'"
        ).fetchone()
    if table != ("integration_service_keys",):
        raise RuntimeError("The packaged upgrade to head did not install the service-key schema")
    print(f"Installed Alembic revision {initial}, its downgrade and upgrade to head passed")
PYTHON
}

verify_native_install() {
  local interpreter=$1 wheel=$2 abi=$3
  local runtime="$output/$abi-runtime"
  uv venv --python "$interpreter" "$runtime"
  uv pip install --python "$runtime/bin/python" --no-deps "$wheel"
  uv pip check --python "$runtime/bin/python"
  "$runtime/bin/python" -I -W error - <<'PYTHON'
import sys
import sysconfig

from fluctara_engine import py_cross_correlate

impulse = [0.0] * 61 + [1.0] + [0.0] * 66
score, lag = py_cross_correlate(impulse, [0.0, *impulse[:-1]], 2)
if lag != 1 or not 0.9 < score < 1.1:
    raise RuntimeError(f"Installed native wheel returned score={score}, lag={lag}")
if sysconfig.get_config_var("Py_GIL_DISABLED") and sys._is_gil_enabled():
    raise RuntimeError("The native wheel enabled the GIL on a free-threaded interpreter")
print(f"Installed native wheel passed the signal probe on {sys.version.split()[0]}")
PYTHON
}

case "$mode" in
  source)
    # Hatch can include ignored wasm-pack files when building from the checkout.
    if ! git diff --quiet; then
      echo 'Stage tracked changes before building release sources.' >&2
      exit 1
    fi
    snapshot="$output/tmp/source"
    git checkout-index --all --prefix="$snapshot/"
    validate-pyproject "$snapshot/pyproject.toml" "$snapshot/${manifest%/*}/pyproject.toml"
    uv build --python "$python" --sdist --wheel --require-hashes \
      --build-constraints "$snapshot/.devcontainer/requirements-build-py3.14.txt" --out-dir "$dist" "$snapshot"
    # Maturin keeps only the engine crates but copies the full workspace lock.
    # Repackage that smaller workspace offline so Cargo can prune unused entries.
    standalone="$output/tmp/engine"
    mkdir -- "$standalone"
    maturin sdist --manifest-path "$snapshot/$manifest" --out "$output/tmp"
    tar -xzf "$output/tmp"/fluctara_python-*.tar.gz -C "$standalone" --strip-components=1
    CARGO_NET_OFFLINE=true maturin sdist --manifest-path "$standalone/${manifest#*/}" --out "$dist"
    engine_sdist=("$dist"/fluctara_python-*.tar.gz)
    unpacked="$output/tmp/check-engine"
    mkdir -- "$unpacked"
    tar -xzf "${engine_sdist[0]}" -C "$unpacked" --strip-components=1
    cargo tree --frozen --manifest-path "$unpacked/${manifest#*/}" --edges normal,build \
      --features pyo3/extension-module > "$checks/engine-dependencies.txt"
    archive_root=${engine_sdist[0]##*/}
    tar -xOf "${engine_sdist[0]}" "${archive_root%.tar.gz}/fluctara_engine.pyi" |
      cmp - "$snapshot/${manifest%/*}/fluctara_engine.pyi"
    twine check --strict "$dist"/*.whl "$dist"/*.tar.gz
    "$python" -m tools.check_distribution_licences "$dist"/*.whl "$dist"/*.tar.gz
    check-wheel-contents "$dist"/*.whl
    verify_source_install | tee "$checks/source-install.txt"
    (cd "$dist" && sha256sum -- *.whl *.tar.gz > SHA256SUMS)
    ;;
  native)
    architecture=$(uname -m)
    platform="manylinux_2_39_$architecture"
    if [[ $(getconf GNU_LIBC_VERSION) != "glibc 2.39" ]]; then
      printf 'Native release builds require glibc 2.39.\n' >&2
      exit 1
    fi
    export UV_PYTHON_INSTALL_DIR="$output/pythons"
    versions=(3.14.10 3.14.10t 3.15.2)
    uv python install --no-bin "${versions[@]}"
    # The commit clock fixes ZIP timestamps and the generated CycloneDX identity.
    SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
    export SOURCE_DATE_EPOCH
    export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$output/target}"
    sysroot=$(rustc --print sysroot)
    # Cargo separates encoded flags with ASCII unit separators, including for paths with spaces.
    printf -v CARGO_ENCODED_RUSTFLAGS '%s\x1f%s\x1f%s\x1f%s' \
      "--remap-path-prefix=$PWD=/source" \
      "--remap-path-prefix=$CARGO_TARGET_DIR=/build" \
      "--remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=/cargo" \
      "--remap-path-prefix=$sysroot=/rust"
    export CARGO_ENCODED_RUSTFLAGS
    mkdir -- "$output/unrepaired" "$output/prepared"
    for version in "${versions[@]}"; do
      interpreter=$(uv python find --managed-python "$version")
      abi=$("$interpreter" -I -c '
import sys
tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
print(f"{tag}-{tag}{sys.abiflags}")
')
      maturin build --release --locked --compatibility linux --interpreter "$interpreter" \
        --manifest-path "$manifest" --out "$output/unrepaired"
      input=("$output/unrepaired"/fluctara_python-*-"$abi"-linux_"$architecture".whl)
      "$python" -m tools.reproducible_wheel "${input[0]}" "$output/prepared"
      auditwheel repair --plat "$platform" --only-plat --wheel-dir "$dist" "$output/prepared/${input[0]##*/}"
      candidate=("$dist"/fluctara_python-*-"$abi"-"$platform".whl)
      auditwheel show "${candidate[0]}" | tee "$checks/$abi-abi.txt"
      verify_native_install "$interpreter" "${candidate[0]}" "$abi" | tee "$checks/$abi-install.txt"
    done
    twine check --strict "$dist"/*.whl
    "$python" -m tools.check_distribution_licences "$dist"/*.whl
    check-wheel-contents "$dist"/*.whl
    (cd "$dist" && sha256sum -- *.whl > SHA256SUMS)
    ;;
  *) printf 'Unknown release packaging mode: %s\n' "$mode" >&2; exit 2 ;;
esac
