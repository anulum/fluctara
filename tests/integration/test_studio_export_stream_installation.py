# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Genuine Studio stream installation boundaries
"""Refuse absent and incomplete native packages through real public stream constructors."""

import json
import os
import site
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("namespace", [False, True])
def test_real_engine_absence_and_missing_package_interfaces_never_select_reference_silently(
    tmp_path: Path, namespace: bool
) -> None:
    """A fresh isolated interpreter refuses native construction while explicit reference works."""
    dependencies = tmp_path / "real-dependencies"
    dependencies.mkdir(mode=0o700)
    for directory in site.getsitepackages():
        for dependency in Path(directory).iterdir():
            if dependency.name.startswith("fluctara_engine") or dependency.suffix == ".pth":
                continue
            destination = dependencies / dependency.name
            if not destination.exists():
                destination.symlink_to(dependency, target_is_directory=dependency.is_dir())
    if namespace:
        (dependencies / "fluctara_engine").mkdir()
    source = Path(__file__).parents[2] / "src"
    program = """
import json,os
from fluctara.studio.export_streams import (
    TonalConfiguration,TonalStream,NoiseConfiguration,NoiseStream,StudioNativeUnavailable)
import coverage
measured=coverage.process_startup()
tonal=TonalConfiguration(sample_rate=44100,left_hz=220.0,right_hz=230.0,pulse_hz=10.0,
    amplitude=0.25,isochronic=False,duty_cycle=0.5)
noise=NoiseConfiguration(seed=42,color='pink',amplitude=0.25)
failures=[]
try:
    for factory,configuration in ((TonalStream,tonal),(NoiseStream,noise)):
        try:factory(configuration,backend='native')
        except StudioNativeUnavailable as error:failures.append(str(error))
        else:raise AssertionError('Required native construction silently succeeded')
        reference=factory(configuration,backend='python')
        samples=reference.generate(128)
        assert samples.size>=128 and (abs(samples)<=0.25).all() and (samples!=0).any()
    print(json.dumps(failures))
finally:
    if measured is not None:measured.stop();measured.save()
"""
    result = subprocess.run(
        [sys.executable, "-B", "-S", "-c", program],
        env=dict(os.environ, PYTHONPATH=os.pathsep.join((str(dependencies), str(source)))),
        capture_output=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr.decode()
    expected = (
        "Installed audio engine lacks the Studio stream interface"
        if namespace
        else "Compiled Studio streams are unavailable"
    )
    assert json.loads(result.stdout) == [expected, expected]
