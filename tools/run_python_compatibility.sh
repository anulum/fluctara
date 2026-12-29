#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resolve and exercise an installed Python compatibility build
set -euo pipefail

if [[ $# -ne 3 ]]; then
  printf '%s\n' "Usage: bash $0 LANE PYTHON OUTPUT_DIRECTORY" >&2
  exit 2
fi

lane=$1
python=$2
output=$3
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
mkdir -- "$output"
output=$(cd -- "$output" && pwd)
mkdir -- "$output/tmp"
export TMPDIR="$output/tmp" TMP="$output/tmp" TEMP="$output/tmp"
env_python="$output/runtime/bin/python"

strategy=highest
profile=(--extra all)
case "$lane" in
  lowest) strategy=lowest-direct ;;
  free-threaded) profile=(--only-binary :all:) ;;
  arm64|latest|prerelease|stable) ;;
  *) printf 'Unknown compatibility lane: %s\n' "$lane" >&2; exit 2 ;;
esac

unset PYTHONPATH PYTHONHOME
export PYTHONNOUSERSITE=1
{
  printf 'Lane: %s\n' "$lane"
  git rev-parse HEAD
  uv --version
  "$python" -VV
  uname -m
} | tee "$output/environment.txt"

lock="$output/requirements.txt"
if [[ "$lane" == stable ]]; then
  minor=$("$python" -I -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
  cp -- "requirements/ci/requirements-ci-py$minor.txt" "$lock"
  lock="$output/pylock.toml"
  # The production interpreter (the floor in pyproject.toml) owns pylock.toml.
  production=$(sed -n 's/^requires-python = ">=\(.*\)"$/\1/p' pyproject.toml)
  if [[ "$minor" == "$production" ]]; then
    cp -- pylock.toml "$lock"
  else
    cp -- "pylock.ci-py${minor/.}.toml" "$lock"
  fi
else
  resolved=0
  uv pip compile pyproject.toml --python "$python" --resolution "$strategy" \
    --prerelease if-necessary "${profile[@]}" \
    --generate-hashes --quiet --output-file "$lock" 2> "$output/resolution.txt" || resolved=$?
  cat -- "$output/resolution.txt" >&2
  if [[ "$resolved" -ne 0 ]]; then
    # Only a prerelease may wait for wheels. Exit code 75 says "not tested", never "passed".
    abi=$("$python" -I -c 'import sys; print(f"cp{sys.version_info.major}{sys.version_info.minor}")')
    if [[ "$lane" == prerelease ]] \
      && "$python" -I tools/prerelease_wheel_gap.py "$output/resolution.txt" "$abi" \
        > "$output/not-tested.txt"; then
      printf 'Not tested: %s\n' "$(<"$output/not-tested.txt")"
      exit 75
    fi
    exit "$resolved"
  fi
fi
uv venv --python "$python" "$output/runtime"
uv pip sync --python "$env_python" --require-hashes "$lock"
uv build --python "$python" --wheel --build-constraints .devcontainer/requirements-build-py3.14.txt \
  --require-hashes --out-dir "$output/wheels"
uv pip install --python "$env_python" --no-deps "$output"/wheels/fluctara-*.whl

maturin=
if [[ "$lane" == free-threaded || "$lane" == arm64 ]]; then
  uv venv --python "$python" "$output/builder"
  uv pip install --python "$output/builder/bin/python" --only-binary :all: \
    --require-hashes -r requirements/ci/requirements-ci-python-matrix-builder.txt
  maturin="$output/builder/bin/maturin"
elif [[ "$lane" == stable ]]; then
  maturin="$output/runtime/bin/maturin"
fi
if [[ -n "$maturin" ]]; then
  "$maturin" build --release --locked --interpreter "$env_python" \
    --manifest-path fluctara-rs/crates/fluctara-python/Cargo.toml --out "$output/wheels"
  uv pip install --python "$env_python" --no-deps "$output"/wheels/fluctara_python-*.whl
fi

uv pip check --python "$env_python"
runtime_path="$output/runtime/bin:/usr/bin:/bin"
runtime_env=(env -i PATH="$runtime_path" TMPDIR="$TMPDIR" TMP="$TMP" TEMP="$TEMP")
"${runtime_env[@]}" "$output/runtime/bin/fluctara" --version
"${runtime_env[@]}" "$env_python" -I -W error tools/smoke_python_compatibility.py "$lane"
