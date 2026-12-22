# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measured load baseline
"""Reproducible load baseline for the Fluctara API.

The harness starts the API the way production runs it: one ``uvicorn
fluctara.server:create_app --factory`` process with ``FLUCTARA_PRODUCTION=true``, the
production SQLite stores in a fresh data directory, and generated secrets
(:func:`production_env` mirrors ``deploy/setup.sh``). It creates a pool of verified
accounts in that directory, mints their access tokens, and drives each scenario at
increasing concurrency until the scenario fails or the levels run out.

For every level it records operations, errors, throttled answers (HTTP 429), throughput,
p50/p95/p99/max latency, and the server process's CPU and resident memory read from
``/proc``. SQLite has no wait statistics, so database contention shows as lock errors
(counted by reason) and as the latency of the write operations in each scenario. The
knee (:func:`find_knee`) is the first level that stops scaling.

Scenarios:

- ``route_mix``: authenticated HTTP routes in fixed proportions (:data:`ROUTE_MIX`),
  each virtual user sending its next request when the previous one answers.
- ``ws_fanout``: group-session rooms of :data:`ROOM_SIZE` sockets on ``/ws/group``; each
  host broadcasts chat messages and every delivery to every member is timed. The level
  is the number of rooms.
- ``group_session``: whole room lifecycles (create, join by code, start, pings, end),
  timed per cycle, so room-store writes are measured. The level is the number of rooms.
- ``studio_export``: concurrent accounts submit real saved revisions, wait for completed
  jobs and retrieve and verify each WAV against its receipt.

Results go to ``load_baseline.json`` and ``load_baseline.md`` with the commit, the
configuration and the host. Run it on a host other than the WS workstation, for example::

    python tools/load_baseline.py --out .coordination/evidence/FLUCTARA/load_baseline_<date>
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import random
import resource
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Protocol

import httpx
import websockets

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import load_baseline_export as studio

#: Weighted authenticated route mix: (method, path, JSON body or None, weight).
ROUTE_MIX: tuple[tuple[str, str, dict[str, Any] | None, int], ...] = (
    ("GET", "/health", None, 1),
    ("GET", "/api/v1/auth/me", None, 4),
    ("GET", "/api/v1/i18n/profiles", None, 2),
    ("GET", "/api/v1/genus/tests", None, 1),
    ("GET", "/api/v1/genus/protocol", None, 1),
    ("PATCH", "/api/v1/auth/preferences", {"preferences": {"theme": "dark"}}, 1),
)

#: Sockets per group room (the room maximum: one host and nine members).
ROOM_SIZE = 10

#: Default concurrency levels, doubling until failure.
DEFAULT_LEVELS: tuple[int, ...] = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512)

#: A level whose error rate reaches this fraction ends the ramp.
FAILURE_ERROR_RATE = 0.05

#: A level whose p99 latency reaches this many milliseconds ends the ramp.
FAILURE_P99_MS = 10_000.0

#: Chat messages each host sends per second in ``ws_fanout``.
FANOUT_MESSAGES_PER_S = 5.0

#: A delivery not seen within this many seconds counts as an error.
DELIVERY_TIMEOUT_S = 5.0

DEFAULT_SCENARIOS = ("route_mix", "ws_fanout", "group_session")
SCENARIOS = (*DEFAULT_SCENARIOS, studio.SCENARIO)


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile ``q`` (0–100) of ``values``; NaN when there are none."""
    if not values:
        return math.nan
    if not 0.0 <= q <= 100.0:
        raise ValueError("q must lie in 0..100")
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100.0 * len(ordered)))
    return ordered[rank - 1]


@dataclass
class Samples:
    """What the virtual users of one level observed."""

    latencies_ms: list[float] = field(default_factory=list)
    errors: dict[str, int] = field(default_factory=dict)
    throttled: int = 0

    def ok(self, latency_ms: float) -> None:
        """Record one successful operation."""
        self.latencies_ms.append(latency_ms)

    def error(self, reason: str) -> None:
        """Record one failed operation under ``reason``."""
        self.error_n(reason, 1)

    def error_n(self, reason: str, count: int) -> None:
        """Record ``count`` failed operations under ``reason``; zero records nothing."""
        if count > 0:
            self.errors[reason] = self.errors.get(reason, 0) + count

    def merge(self, other: Samples) -> None:
        """Add ``other``'s observations to these."""
        self.latencies_ms.extend(other.latencies_ms)
        self.throttled += other.throttled
        for reason, count in other.errors.items():
            self.error_n(reason, count)


@dataclass(frozen=True)
class LevelResult:
    """One concurrency level of one scenario."""

    scenario: str
    concurrency: int
    duration_s: float
    operations: int
    errors: int
    throttled: int
    throughput_per_s: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float
    cpu_percent: float
    rss_mib_max: float
    error_reasons: dict[str, int]

    @property
    def error_rate(self) -> float:
        """Failed share of all attempted operations (throttled answers count as failed)."""
        attempted = self.operations + self.errors + self.throttled
        return (self.errors + self.throttled) / attempted if attempted else 0.0


def summarise(
    scenario: str,
    concurrency: int,
    duration_s: float,
    samples: Samples,
    cpu_percent: float,
    rss_mib_max: float,
) -> LevelResult:
    """Reduce one level's samples to a :class:`LevelResult`."""
    lat = samples.latencies_ms
    return LevelResult(
        scenario=scenario,
        concurrency=concurrency,
        duration_s=round(duration_s, 3),
        operations=len(lat),
        errors=sum(samples.errors.values()),
        throttled=samples.throttled,
        throughput_per_s=round(len(lat) / duration_s, 2) if duration_s > 0 else 0.0,
        p50_ms=round(percentile(lat, 50), 2),
        p95_ms=round(percentile(lat, 95), 2),
        p99_ms=round(percentile(lat, 99), 2),
        max_ms=round(max(lat), 2) if lat else math.nan,
        cpu_percent=round(cpu_percent, 1),
        rss_mib_max=round(rss_mib_max, 1),
        error_reasons=dict(sorted(samples.errors.items())),
    )


def is_failure(level: LevelResult) -> bool:
    """True when ``level`` failed: too many errors, too slow, or nothing completed."""
    if level.operations == 0:
        return True
    return level.error_rate >= FAILURE_ERROR_RATE or level.p99_ms >= FAILURE_P99_MS


def find_knee(levels: Sequence[LevelResult]) -> int | None:
    """The concurrency at which a scenario stops scaling, or None if it never did.

    It is the first level whose error rate exceeds 1 %, or whose throughput rises by less
    than 10 % over the previous level while its p99 latency rises by more than 50 %.
    """
    for i, level in enumerate(levels):
        if level.error_rate > 0.01:
            return level.concurrency
        if i == 0:
            continue
        prev = levels[i - 1]
        flat = level.throughput_per_s < 1.10 * prev.throughput_per_s
        slower = level.p99_ms > 1.50 * prev.p99_ms
        if flat and slower:
            return level.concurrency
    return None


#: Production keys the server requires that ``deploy/setup.sh`` does not write (set by hand
#: on the host); the harness gives them neutral values.
REQUIRED_BEYOND_SETUP = ("FLUCTARA_WEBAUTHN_RP_ID", "FLUCTARA_WEBAUTHN_ORIGIN")


def production_env(
    data_dir: Path, auth_secret: str, privacy_key: str, phi_key: str
) -> dict[str, str]:
    """The environment ``deploy/setup.sh`` writes for production, rooted at ``data_dir``.

    Mail stays a sink, as in production. Only the data paths and secrets differ, plus the
    keys in :data:`REQUIRED_BEYOND_SETUP`, which production mode requires but the template
    lacks.
    """
    from fluctara.db.engine import sqlite_url_for_path

    d = str(data_dir)
    return {
        "FLUCTARA_AUTH_SECRET": auth_secret,
        "FLUCTARA_PRIVACY_HMAC_KEY": privacy_key,
        "FLUCTARA_PHI_ENCRYPTION_KEY": phi_key,
        "FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC": "true",
        "FLUCTARA_PRODUCTION": "true",
        "FLUCTARA_DB_PATH": f"{d}/app.db",
        "FLUCTARA_DB_URL": sqlite_url_for_path(data_dir / "app.db"),
        "FLUCTARA_AUTH_DB_PATH": f"{d}/auth.db",
        "FLUCTARA_BILLING_DB_PATH": f"{d}/billing.db",
        "FLUCTARA_MAIL_DB_PATH": f"{d}/mail.db",
        "FLUCTARA_RIGHTS_DB_PATH": f"{d}/rights.db",
        "FLUCTARA_DELIVERY_DB_PATH": f"{d}/delivery.db",
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH": f"{d}/evidence-graph.db",
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH": f"{d}/claim-lifecycle.db",
        "FLUCTARA_MAIL_TRANSPORT": "sink",
        "FLUCTARA_MAIL_ALLOW_REAL_SEND": "false",
        "FLUCTARA_IMAP_ALLOW_REAL_POLL": "false",
        "FLUCTARA_MAIL_READINESS_REPORT_PATH": f"{d}/mail-readiness.json",
        "FLUCTARA_LOG_LEVEL": "WARNING",
        "FLUCTARA_HOST": "127.0.0.1",
        "FLUCTARA_WEBAUTHN_RP_ID": "baseline.test",
        "FLUCTARA_WEBAUTHN_ORIGIN": "https://baseline.test",
    }


@dataclass(frozen=True)
class Account:
    """A provisioned account and its access token."""

    user_id: str
    token: str


def provision_accounts(auth_db_path: Path, auth_secret: str, count: int) -> list[Account]:
    """Create ``count`` verified accounts in the auth store and mint their access tokens."""
    from fluctara.platform.auth import create_token
    from fluctara.platform.store import UserStore

    store = UserStore(db_path=str(auth_db_path))
    accounts: list[Account] = []
    for i in range(count):
        user = store.create_user(f"load-{i:05d}@baseline.test", f"Load {i}", secrets.token_hex(16))
        accounts.append(Account(user.id, create_token(user.id, auth_secret, ttl_s=4 * 3600)))
    return accounts


def free_port() -> int:
    """An unused local TCP port."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def read_proc_usage(pid: int) -> tuple[float, float]:
    """CPU seconds used so far and resident memory in MiB of process ``pid`` (Linux ``/proc``)."""
    return _process_usage(pid, include_reaped_children=False)


def _process_usage(pid: int, *, include_reaped_children: bool) -> tuple[float, float]:
    """Read process CPU and RSS and optionally account for already reaped children."""
    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    ticks = os.sysconf("SC_CLK_TCK")
    cpu_ticks = int(stat[11]) + int(stat[12])
    if include_reaped_children:
        cpu_ticks += int(stat[13]) + int(stat[14])
    rss_kib = 0
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            rss_kib = int(line.split()[1])
    return cpu_ticks / ticks, rss_kib / 1024.0


def _child_pids(pid: int) -> set[int]:
    """Read children of every thread, including the Studio worker thread."""
    children: set[int] = set()
    for thread in Path(f"/proc/{pid}/task").iterdir():
        try:
            children.update(int(child) for child in (thread / "children").read_text().split())
        except FileNotFoundError, ProcessLookupError:
            continue
    return children


def read_proc_tree_usage(pid: int) -> tuple[float, float]:
    """Read CPU and aggregate RSS for the API, living descendants and reaped renderers."""
    cpu_s, rss = _process_usage(pid, include_reaped_children=True)
    pending = _child_pids(pid)
    while pending:
        child = pending.pop()
        try:
            child_cpu, child_rss = _process_usage(child, include_reaped_children=True)
            pending.update(_child_pids(child))
        except FileNotFoundError, ProcessLookupError:
            continue
        cpu_s += child_cpu
        rss += child_rss
    return cpu_s, rss


class MeasuredServer(Protocol):
    """What a ramp needs of the server under test."""

    @property
    def base_url(self) -> str:
        """The server's HTTP base URL."""
        ...

    @property
    def pid(self) -> int:
        """The server's process id, read in /proc."""
        ...

    def take_rss_peak(self) -> float:
        """The peak resident memory since the last call, in MiB."""
        ...


class ServerProcess:
    """The API under test, started like production and sampled while it runs."""

    def __init__(self, env: Mapping[str, str], port: int, cpus: str | None, log_path: Path) -> None:
        """Prepare the server on ``port``; ``cpus`` is a ``taskset`` list or None."""
        self.port = port
        self.base_url = f"http://127.0.0.1:{port}"
        self._env = {**os.environ, **env}
        self._measure_renderers = env.get("FLUCTARA_STUDIO_EXPORTS_ENABLED") == "true"
        self._cpus = cpus
        self._log_path = log_path
        self._proc: subprocess.Popen[bytes] | None = None
        self._rss_peak = 0.0
        self._stop_sampler = threading.Event()
        self._sampler: threading.Thread | None = None

    def command(self) -> list[str]:
        """The command line, as production runs it (one process, factory app)."""
        cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "fluctara.server:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--log-level",
            "warning",
        ]
        return (["taskset", "-c", self._cpus] if self._cpus else []) + cmd

    def start(self, timeout_s: float = 90.0) -> None:
        """Start the server and wait until ``/health`` answers 200."""
        with self._log_path.open("wb") as log:
            self._proc = subprocess.Popen(self.command(), env=self._env, stdout=log, stderr=log)
        deadline = time.monotonic() + timeout_s
        while not self._healthy():
            if self._proc.poll() is not None:
                raise RuntimeError(
                    f"server exited with {self._proc.returncode}; see {self._log_path}"
                )
            if time.monotonic() >= deadline:
                self.stop()
                raise RuntimeError(
                    f"server not healthy within {timeout_s:.0f} s; see {self._log_path}"
                )
            time.sleep(0.25)
        self._sampler = threading.Thread(target=self._sample_rss, daemon=True)
        self._sampler.start()

    def _healthy(self) -> bool:
        """True once ``/health`` answers 200; a refused or failed request is not yet."""
        try:
            return httpx.get(f"{self.base_url}/health", timeout=2.0).status_code == 200
        except httpx.HTTPError:
            return False

    @property
    def pid(self) -> int:
        """The server process id."""
        if self._proc is None:
            raise RuntimeError("server not started")
        return self._proc.pid

    def _usage(self) -> tuple[float, float]:
        """Include renderer subprocesses for Studio export measurement."""
        if self._measure_renderers:
            return read_proc_tree_usage(self.pid)
        return read_proc_usage(self.pid)

    def _sample_rss(self) -> None:
        """Track the peak resident memory every half second until stopped."""
        while not self._stop_sampler.wait(0.5):
            try:
                self._rss_peak = max(self._rss_peak, self._usage()[1])
            except OSError:
                continue

    def take_rss_peak(self) -> float:
        """The peak resident memory since the last call, in MiB, and reset it."""
        peak, self._rss_peak = self._rss_peak, self._usage()[1]
        return max(peak, self._rss_peak)

    def stop(self, timeout_s: float = 20.0) -> None:
        """Stop the sampler and the server, killing it if it outlives ``timeout_s``."""
        self._stop_sampler.set()
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()


class RouteMix:
    """Weighted, seeded choice of the next route."""

    def __init__(self, seed: int) -> None:
        """Seed the choice so a run is reproducible."""
        self._rng = random.Random(seed)
        self._routes = [route[:3] for route in ROUTE_MIX]
        self._weights = [route[3] for route in ROUTE_MIX]

    def next(self) -> tuple[str, str, dict[str, Any] | None]:
        """The next (method, path, body)."""
        return self._rng.choices(self._routes, weights=self._weights, k=1)[0]


async def _route_mix_user(
    client: httpx.AsyncClient, token: str, seed: int, stop_at: float, samples: Samples
) -> None:
    """One virtual user: send the next route as soon as the previous one answers."""
    mix = RouteMix(seed)
    headers = {"Authorization": f"Bearer {token}"}
    while time.monotonic() < stop_at:
        method, path, body = mix.next()
        t0 = time.perf_counter()
        try:
            response = await client.request(method, path, json=body, headers=headers)
        except httpx.HTTPError as exc:
            samples.error(type(exc).__name__)
            continue
        ms = (time.perf_counter() - t0) * 1000.0
        if response.status_code == 429:
            samples.throttled += 1
        elif response.status_code >= 400:
            samples.error(f"HTTP {response.status_code} {method} {path}")
        else:
            samples.ok(ms)


async def route_mix_level(
    base_url: str, accounts: Sequence[Account], concurrency: int, duration_s: float, seed: int
) -> Samples:
    """Run ``concurrency`` route-mix users for ``duration_s`` seconds."""
    samples = Samples()
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=30.0) as client:
        stop_at = time.monotonic() + duration_s
        await asyncio.gather(
            *(
                _route_mix_user(
                    client, accounts[i % len(accounts)].token, seed + i, stop_at, samples
                )
                for i in range(concurrency)
            )
        )
    return samples


def _ws_url(base_url: str, token: str) -> str:
    """The group-session socket URL for ``token``."""
    # http becomes ws, and https becomes wss.
    return f"ws{base_url.removeprefix('http')}/ws/group?token={token}"


async def _recv_type(ws: Any, wanted: str, timeout_s: float) -> dict[str, Any]:
    """Read frames until one of type ``wanted``; an error frame or silence raises."""
    deadline = time.monotonic() + timeout_s
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"no {wanted} within {timeout_s} s")
        frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=remaining))
        if frame.get("type") == wanted:
            return dict(frame)
        if frame.get("type") == "error":
            raise RuntimeError(f"server error: {frame.get('msg')}")


async def _close_sockets(sockets: Sequence[Any]) -> None:
    """Close every opened socket without letting one broken close skip the rest."""
    await asyncio.gather(*(ws.close() for ws in sockets), return_exceptions=True)


async def _open_room(base_url: str, members: Sequence[Account]) -> tuple[list[Any], str]:
    """Connect ``members`` (the first is the host), create a room and join the rest by code."""
    sockets: list[Any] = []
    try:
        for account in members:
            sockets.append(
                await websockets.connect(_ws_url(base_url, account.token), max_size=None)
            )
        host = sockets[0]
        await host.send(json.dumps({"action": "create", "max_participants": len(members)}))
        created = await _recv_type(host, "room_created", 10.0)
        for ws in sockets[1:]:
            await ws.send(json.dumps({"action": "join", "code": created["join_code"]}))
            await _recv_type(ws, "joined", 10.0)
        return sockets, str(created["room_id"])
    except BaseException:
        await _close_sockets(sockets)
        raise


async def _fanout_room(
    base_url: str, members: Sequence[Account], duration_s: float, samples: Samples
) -> None:
    """Open one room, broadcast chat for ``duration_s``, and time every delivery.

    The broadcast clock starts once the room is open: on a loaded host opening the
    room can take longer than the whole broadcast, and a clock started before it
    would leave the level without a single message.
    """
    try:
        sockets, _room = await _open_room(base_url, members)
    except (OSError, RuntimeError, TimeoutError, websockets.WebSocketException) as exc:
        samples.error(f"room setup: {type(exc).__name__}")
        return
    stop_at = time.monotonic() + duration_s
    pending: dict[str, float] = {}
    expected = len(sockets)

    async def receive(ws: Any) -> None:
        """Time this member's chat deliveries until the socket closes or falls silent."""
        while True:
            try:
                frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=DELIVERY_TIMEOUT_S))
            except TimeoutError, websockets.WebSocketException:
                return
            if frame.get("type") == "chat":
                samples.ok((time.perf_counter() - pending[str(frame["text"])]) * 1000.0)

    readers = [asyncio.create_task(receive(ws)) for ws in sockets]
    seq = 0
    interval = 1.0 / FANOUT_MESSAGES_PER_S
    try:
        while time.monotonic() < stop_at:
            text = f"m{seq}"
            pending[text] = time.perf_counter()
            await sockets[0].send(json.dumps({"action": "chat", "text": text}))
            seq += 1
            await asyncio.sleep(interval)
        await asyncio.sleep(min(DELIVERY_TIMEOUT_S, 2.0))
    finally:
        await _close_sockets(sockets)
        await asyncio.gather(*readers, return_exceptions=True)
    samples.error_n("undelivered", seq * expected - len(samples.latencies_ms))


async def ws_fanout_level(
    base_url: str, accounts: Sequence[Account], rooms: int, duration_s: float
) -> Samples:
    """``rooms`` rooms of :data:`ROOM_SIZE` sockets; every host broadcasts for ``duration_s``."""
    per_room = [Samples() for _ in range(rooms)]
    await asyncio.gather(
        *(
            _fanout_room(
                base_url,
                [accounts[(r * ROOM_SIZE + k) % len(accounts)] for k in range(ROOM_SIZE)],
                duration_s,
                per_room[r],
            )
            for r in range(rooms)
        )
    )
    merged = Samples()
    for room_samples in per_room:
        merged.merge(room_samples)
    return merged


async def _session_cycles(
    base_url: str, members: Sequence[Account], stop_at: float, samples: Samples
) -> None:
    """Run room lifecycles until ``stop_at``, timing each whole cycle."""
    while time.monotonic() < stop_at:
        t0 = time.perf_counter()
        sockets: list[Any] = []
        try:
            sockets, _room = await _open_room(base_url, members)
            await sockets[0].send(json.dumps({"action": "start", "lead_seconds": 2}))
            await _recv_type(sockets[0], "session_started", 10.0)
            for ws in sockets:
                await ws.send(json.dumps({"action": "ping", "t0": time.time() * 1000.0}))
                await _recv_type(ws, "pong", 10.0)
            await sockets[0].send(json.dumps({"action": "leave"}))
            samples.ok((time.perf_counter() - t0) * 1000.0)
        except (OSError, RuntimeError, TimeoutError, websockets.WebSocketException) as exc:
            samples.error(f"cycle: {type(exc).__name__}")
        finally:
            await _close_sockets(sockets)


async def group_session_level(
    base_url: str, accounts: Sequence[Account], rooms: int, duration_s: float
) -> Samples:
    """``rooms`` concurrent room lifecycles of four sockets each, repeated for ``duration_s``."""
    samples = Samples()
    stop_at = time.monotonic() + duration_s
    await asyncio.gather(
        *(
            _session_cycles(
                base_url,
                [accounts[(r * 4 + k) % len(accounts)] for k in range(4)],
                stop_at,
                samples,
            )
            for r in range(rooms)
        )
    )
    return samples


def smoke_check(base_url: str, token: str) -> list[str]:
    """Problems with the route mix on this server: every route must answer 2xx once."""
    problems = []
    with httpx.Client(base_url=base_url, timeout=30.0) as client:
        for method, path, body, _weight in ROUTE_MIX:
            response = client.request(
                method, path, json=body, headers={"Authorization": f"Bearer {token}"}
            )
            if response.status_code >= 300:
                problems.append(f"{method} {path} -> {response.status_code}")
    return problems


ScenarioRunner = Callable[[str, Sequence[Account], int, float], Coroutine[Any, Any, Samples]]


def _runner(name: str, seed: int) -> ScenarioRunner:
    """The level runner for scenario ``name``."""
    if name == "route_mix":
        return lambda url, acc, level, dur: route_mix_level(url, acc, level, dur, seed)
    if name == "ws_fanout":
        return ws_fanout_level
    if name == "group_session":
        return group_session_level
    raise ValueError(f"unknown scenario {name!r}; choose from {', '.join(SCENARIOS)}")


def run_ramp(
    server: MeasuredServer,
    accounts: Sequence[Account],
    scenario: str,
    levels: Sequence[int],
    duration_s: float,
    warmup_s: float,
    seed: int,
) -> list[LevelResult]:
    """Run ``scenario`` at each level until it fails; return every level run."""
    is_studio = scenario == studio.SCENARIO
    runner = None if is_studio else _runner(scenario, seed)
    studio_projects: list[studio.ExportProject] = []
    read_usage = read_proc_tree_usage if is_studio else read_proc_usage
    results: list[LevelResult] = []
    for level in levels:
        run_level: Callable[[float], Coroutine[Any, Any, Samples]]
        if runner is None:
            new_tokens = [account.token for account in accounts[len(studio_projects) : level]]
            studio_projects.extend(
                asyncio.run(studio.prepare_projects(server.base_url, new_tokens))
            )
            run_level = partial(_studio_export_level, server.base_url, studio_projects[:level])
        else:
            run_level = partial(runner, server.base_url, accounts, level)
        if warmup_s > 0:
            warmup = asyncio.run(run_level(warmup_s))
            if any(reason.startswith(studio.UNSETTLED) for reason in warmup.errors):
                raise RuntimeError("Studio export warm-up left an unsettled job")
        cpu0, _ = read_usage(server.pid)
        server.take_rss_peak()
        t0 = time.monotonic()
        samples = asyncio.run(run_level(duration_s))
        elapsed = time.monotonic() - t0
        cpu1, _ = read_usage(server.pid)
        result = summarise(
            scenario,
            level,
            elapsed,
            samples,
            100.0 * (cpu1 - cpu0) / elapsed,
            server.take_rss_peak(),
        )
        results.append(result)
        print(json.dumps(asdict(result)), flush=True)
        unsettled = any(reason.startswith(studio.UNSETTLED) for reason in samples.errors)
        if is_failure(result) or unsettled:
            break
    return results


async def _studio_export_level(
    base_url: str, projects: Sequence[studio.ExportProject], duration_s: float
) -> Samples:
    """Drive the prepared Studio users through the common statistics collector."""
    samples = Samples()
    await studio.run_exports(base_url, projects, duration_s, samples)
    return samples


def git_commit(repo: Path) -> str:
    """The checked-out commit of ``repo``, with ``+dirty`` when the tree has changes."""
    head = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    )
    dirty = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    )
    return head.stdout.strip() + ("+dirty" if dirty.stdout.strip() else "")


def render_markdown(report: Mapping[str, Any]) -> str:
    """A readable summary of ``report`` (the JSON written beside it)."""
    host, config = report["host"], report["config"]
    lines = [
        "# Load baseline",
        "",
        f"- Commit: `{report['commit']}`",
        f"- Started: {report['started_utc']}; host: {host['machine']}, "
        f"{host['cpu_count']} CPUs; server CPUs: {config['server_cpus'] or 'all'}"
        + (
            f"; nofile: {host['rlimit_nofile'][0]}/{host['rlimit_nofile'][1]}"
            if "rlimit_nofile" in host
            else ""
        ),
        f"- Levels: {report['config']['levels']}; {report['config']['duration_s']} s each after "
        f"{report['config']['warmup_s']} s warm-up; {report['config']['accounts']} accounts",
        "",
    ]
    for name, scenario in report["scenarios"].items():
        knee = scenario["knee"]
        lines += [
            f"## {name}",
            "",
            f"Knee: **{knee if knee is not None else 'not reached'}**"
            + ("" if knee is None else " (concurrency)"),
            "",
            "| Level | Ops/s | p50 ms | p95 ms | p99 ms | Errors | 429 | CPU % | RSS MiB |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for lv in scenario["levels"]:
            cells = (
                "concurrency",
                "throughput_per_s",
                "p50_ms",
                "p95_ms",
                "p99_ms",
                "errors",
                "throttled",
                "cpu_percent",
                "rss_mib_max",
            )
            lines.append("| " + " | ".join(str(lv[c]) for c in cells) + " |")
        reasons: dict[str, int] = {}
        for lv in scenario["levels"]:
            for reason, n in lv["error_reasons"].items():
                reasons[reason] = reasons.get(reason, 0) + n
        if reasons:
            lines += [
                "",
                "Errors by reason: " + ", ".join(f"{k}: {v}" for k, v in sorted(reasons.items())),
            ]
        lines.append("")
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse the command line."""
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    p.add_argument("--out", type=Path, required=True, help="directory for load_baseline.json/.md")
    p.add_argument("--scenarios", default=",".join(DEFAULT_SCENARIOS))
    p.add_argument("--levels", default=",".join(str(v) for v in DEFAULT_LEVELS))
    p.add_argument("--duration", type=float, default=20.0, help="seconds measured per level")
    p.add_argument("--warmup", type=float, default=3.0, help="unmeasured seconds before each level")
    p.add_argument("--accounts", type=int, default=1024)
    p.add_argument("--server-cpus", default=None, help="taskset CPU list for the server, e.g. 0-3")
    p.add_argument("--seed", type=int, default=20261126)
    args = p.parse_args(argv)
    args.scenario_list = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    for s in args.scenario_list:
        if s not in SCENARIOS:
            p.error(f"unknown scenario {s!r}; choose from {', '.join(SCENARIOS)}")
    try:
        args.level_list = [int(v) for v in args.levels.split(",") if v.strip()]
    except ValueError:
        p.error("--levels must be comma-separated integers")
    if (
        not args.level_list
        or any(v < 1 for v in args.level_list)
        or args.level_list != sorted(args.level_list)
    ):
        p.error("--levels must be increasing positive integers")
    if args.duration <= 0 or args.warmup < 0 or args.accounts < ROOM_SIZE:
        p.error(f"--duration must be > 0, --warmup >= 0 and --accounts >= {ROOM_SIZE}")
    if studio.SCENARIO in args.scenario_list and max(args.level_list) > args.accounts:
        p.error("studio_export requires a distinct account for every concurrent user")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    """Run the baseline and write its report.

    Returns 0 on success, and 2 when a route of the mix fails its smoke check.
    """
    args = parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    repo = Path(__file__).resolve().parents[1]
    studio_selected = studio.SCENARIO in args.scenario_list
    data_dir = Path(
        tempfile.mkdtemp(
            prefix="fluctara-load-", dir=args.out.resolve() if studio_selected else None
        )
    )
    auth_secret, privacy_key = secrets.token_hex(32), secrets.token_hex(32)
    env = production_env(data_dir, auth_secret, privacy_key, secrets.token_hex(32))
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    scenarios: dict[str, Any] = {}
    server_commands: dict[str, list[str]] = {}
    smoke_checked = False
    try:
        accounts = provision_accounts(
            Path(env["FLUCTARA_AUTH_DB_PATH"]), auth_secret, args.accounts
        )
        for name in args.scenario_list:
            scenario_env = env
            if name == studio.SCENARIO:
                scenario_env = {
                    **env,
                    "FLUCTARA_STUDIO_WRITES_ENABLED": "true",
                    "FLUCTARA_STUDIO_EXPORTS_ENABLED": "true",
                    "FLUCTARA_STUDIO_EXPORT_ROOT": str(data_dir / "studio-exports"),
                }
            server = ServerProcess(
                scenario_env, free_port(), args.server_cpus, args.out / f"server_{name}.log"
            )
            server_commands[name] = server.command()
            try:
                server.start()
                if not smoke_checked:
                    problems = smoke_check(server.base_url, accounts[0].token)
                    if problems:
                        print(
                            "route mix smoke check failed: " + "; ".join(problems),
                            file=sys.stderr,
                        )
                        return 2
                    smoke_checked = True
                levels = run_ramp(
                    server,
                    accounts,
                    name,
                    args.level_list,
                    args.duration,
                    args.warmup,
                    args.seed,
                )
                scenarios[name] = {
                    "knee": find_knee(levels),
                    "levels": [asdict(lv) for lv in levels],
                }
            finally:
                server.stop()
    finally:
        shutil.rmtree(data_dir, ignore_errors=True)
    report = {
        "schema": "fluctara.load-baseline.v1",
        "commit": git_commit(repo),
        "started_utc": started,
        "host": {
            "machine": platform.node(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "rlimit_nofile": list(resource.getrlimit(resource.RLIMIT_NOFILE)),
        },
        "config": {
            "levels": args.level_list,
            "duration_s": args.duration,
            "warmup_s": args.warmup,
            "accounts": args.accounts,
            "backplane": "redis" if os.environ.get("FLUCTARA_REDIS_URL") else "local",
            "server_cpus": args.server_cpus,
            "seed": args.seed,
            "server_command": server_commands[args.scenario_list[0]],
            "server_commands": server_commands,
            "environment": {k: v for k, v in env.items() if "SECRET" not in k and "KEY" not in k},
            "route_mix": [[m, path, w] for m, path, _b, w in ROUTE_MIX],
            "room_size": ROOM_SIZE,
            "fanout_messages_per_s": FANOUT_MESSAGES_PER_S,
            **(
                {
                    "studio_export": {
                        "content": studio.EXPORT_CONTENT,
                        "settings": studio.EXPORT_SETTINGS,
                        "job_deadline_s": studio.JOB_DEADLINE_S,
                        "poll_interval_s": studio.POLL_INTERVAL_S,
                        "usage_scope": "api and renderer process tree",
                    }
                }
                if studio_selected
                else {}
            ),
        },
        "scenarios": scenarios,
    }
    (args.out / "load_baseline.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    (args.out / "load_baseline.md").write_text(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
