# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Probe installed wheels in the Python compatibility lanes
"""Exercise installed Python, service and native interfaces across the CI matrix."""

from __future__ import annotations

import argparse
import asyncio
import gc
import os
import platform
import socket
import sys
import sysconfig
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from threading import Barrier


def _require_free_threading() -> None:
    """Require a free-threaded build with the GIL actually disabled."""
    get_gil = getattr(sys, "_is_gil_enabled", None)
    if sysconfig.get_config_var("Py_GIL_DISABLED") != 1 or get_gil is None or get_gil():
        raise RuntimeError("The free-threaded lane requires a disabled GIL")


def _check_embed() -> None:
    """Exercise the installed SDK and require a finite downward adjustment."""
    from fluctara.embed import BiometricReading, RegulationSession

    decision = RegulationSession().observe(BiometricReading(coherence=0.4))
    if not decision.adjusted or not 0.0 < decision.target_beat_hz < 10.0:
        raise RuntimeError(f"Unexpected regulation decision: {decision!r}")
    print(f"SDK regulation passed: {decision.target_beat_hz:.3f} Hz")


def _check_native() -> None:
    """Run a deterministic Rust signal operation through independent Python threads."""
    import fluctara_engine

    rendezvous = Barrier(2, timeout=10)
    impulse = [0.0] * 61 + [1.0] + [0.0] * 66

    def correlate(lag: int) -> list[tuple[float, int]]:
        """Correlate the impulse with one shifted copy in its own worker."""
        shifted = [0.0] * lag + impulse[: len(impulse) - lag]
        rendezvous.wait()
        return [fluctara_engine.py_cross_correlate(impulse, shifted, 2) for _ in range(16)]

    with ThreadPoolExecutor(max_workers=2) as workers:
        for expected_lag, results in enumerate(workers.map(correlate, (0, 1))):
            if any(not 0.9 < score < 1.1 or lag != expected_lag for score, lag in results):
                raise RuntimeError(f"Native autocorrelation returned {results!r}")
    print("Rust signal operation passed on the installed wheel")


async def _check_service() -> None:
    """Serve the configured ASGI app over loopback and probe health endpoints."""
    import httpx
    import uvicorn

    from fluctara.db.engine import sqlite_url_for_path

    original_directory = Path.cwd()
    with TemporaryDirectory(prefix="fluctara-compatibility-") as state, socket.socket() as listener:
        root = Path(state)
        os.environ["FLUCTARA_AUTH_SECRET"] = token_urlsafe(32)
        os.environ["FLUCTARA_DB_URL"] = sqlite_url_for_path(root / "service.db")
        os.environ["FLUCTARA_DB_PATH"] = str(root / "service.db")
        os.chdir(root)
        try:
            from fluctara.server import create_app

            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(create_app(), lifespan="on", log_config=None))
            server_task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(60):
                    while not server.started:
                        if server_task.done():
                            await server_task
                            raise RuntimeError("Fluctara exited before listening")
                        await asyncio.sleep(0.05)
                    async with httpx.AsyncClient(
                        base_url=f"http://127.0.0.1:{port}", trust_env=False
                    ) as client:
                        for route in ("/live", "/ready"):
                            response = await client.get(route)
                            if route == "/ready":
                                # The worker becomes ready after its first successful poll.
                                for _ in range(40):
                                    if response.status_code != 503:
                                        break
                                    await asyncio.sleep(0.25)
                                    response = await client.get(route)
                            if response.status_code != 200 or response.json()["status"] != "ok":
                                raise RuntimeError(
                                    f"{route} returned HTTP {response.status_code}: {response.text}"
                                )
                            print(f"{route} returned HTTP {response.status_code} with status ok")
            finally:
                server.should_exit = True
                await server_task
        finally:
            os.chdir(original_directory)


def _check_restarts() -> None:
    """Exercise two real server lifetimes and fail on ignored resource warnings.

    SQLite warns during finalisation on Python 3.13 and later. With -W error
    these exceptions reach the unraisable hook, so preserve the traceback and
    turn the event into a failing process status after each shutdown.
    """
    original = sys.unraisablehook
    leaked = False

    def observe(event: sys.UnraisableHookArgs) -> None:
        """Record resource failures while forwarding every diagnostic unchanged."""
        nonlocal leaked
        if isinstance(event.exc_value, ResourceWarning):
            leaked = True
        original(event)

    with warnings.catch_warnings():
        warnings.simplefilter("error", ResourceWarning)
        sys.unraisablehook = observe
        try:
            for cycle in (1, 2):
                asyncio.run(_check_service())
                gc.collect()
                if leaked:
                    raise RuntimeError(f"Resource warning during service cycle {cycle}")
                print(f"Service cycle {cycle} stopped cleanly")
        finally:
            sys.unraisablehook = original


def main() -> None:
    """Select the compatibility contract assigned to the current interpreter."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "lane", choices=("lowest", "free-threaded", "arm64", "prerelease", "latest", "stable")
    )
    lane = parser.parse_args().lane
    if lane == "free-threaded":
        _require_free_threading()
    if lane == "arm64" and platform.machine() != "aarch64":
        raise RuntimeError(f"The ARM64 lane is running on {platform.machine()}")
    if lane == "prerelease" and sys.version_info.releaselevel == "final":
        raise RuntimeError(f"The prerelease lane is running on stable Python {sys.version}")
    if lane == "stable" and (
        sys.version_info.releaselevel != "final" or sysconfig.get_config_var("Py_GIL_DISABLED")
    ):
        raise RuntimeError(f"The stable lane requires a stable GIL-enabled build: {sys.version}")
    _check_embed()
    if lane in {"arm64", "free-threaded", "stable"}:
        _check_native()
    if lane == "free-threaded":
        _require_free_threading()
        print("GIL stayed disabled through SDK and concurrent Rust calls")
    else:
        _check_restarts()


if __name__ == "__main__":
    main()
