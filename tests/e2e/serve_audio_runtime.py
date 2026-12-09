# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Isolated real audio browser-test API
"""Serve native audio and actual authentication with disposable account and billing stores."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import os
import secrets
import shutil
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import Protocol
from uuid import uuid4

from fluctara.db.engine import sqlite_url_for_path

# The durability rule is the production one, so the harness cannot select scratch
# storage that the Studio export runtime would refuse.
from fluctara.studio.export_runtime import durable_device_ids, on_durable_storage, read_mountinfo


def select_durable_scratch_parent(
    candidates: Sequence[Path],
    *,
    mountinfo: str,
    stat_fn: Callable[[Path], os.stat_result] = Path.stat,
    exists_fn: Callable[[Path], bool] = Path.exists,
    is_symlink_fn: Callable[[Path], bool] = Path.is_symlink,
) -> Path:
    """Select the first candidate directory residing on a persistent non-root mount.

    Parameters
    ----------
    candidates : Sequence[Path]
        Ordered absolute candidate directories (for example ``TMPDIR`` then ``output/``).
    mountinfo : str
        Contents of ``/proc/self/mountinfo``.
    stat_fn : Callable[[Path], os.stat_result]
        ``stat`` lookup for device comparison.
    exists_fn : Callable[[Path], bool]
        Existence predicate used while walking up to the nearest existing ancestor.
    is_symlink_fn : Callable[[Path], bool]
        Symlink predicate used to reject symlink leaves.

    Returns
    -------
    Path
        First candidate whose backing filesystem is persistent and distinct from ``/``.

    Raises
    ------
    RuntimeError
        If no candidate resides on a persistent non-root filesystem.
    """
    durable_devices = durable_device_ids(mountinfo)
    root_dev = stat_fn(Path("/")).st_dev
    for candidate in candidates:
        if not candidate.is_absolute() or is_symlink_fn(candidate):
            continue
        if on_durable_storage(candidate, durable_devices, root_dev, stat=stat_fn, exists=exists_fn):
            return candidate
    raise RuntimeError(
        "Studio export tests need one of these on a persistent non-root filesystem "
        f"(ext2/3/4, xfs, btrfs, f2fs, zfs): {', '.join(map(str, candidates))}."
    )


def preflight_studio_export_runtime(
    *,
    which_fn: Callable[[str], str | None] = shutil.which,
    find_spec_fn: Callable[[str], object | None] = importlib.util.find_spec,
    import_module_fn: Callable[[str], object] = importlib.import_module,
) -> None:
    """Verify native Studio export streams and host codec tools without building.

    Raises
    ------
    RuntimeError
        If ``fluctara_engine`` is missing or stale, or required host tools are absent.
    """
    if find_spec_fn("fluctara_engine") is None:
        raise RuntimeError(
            "fluctara_engine is not installed; build with: "
            "maturin develop --release --locked -m fluctara-rs/crates/fluctara-python/Cargo.toml"
        )
    engine = import_module_fn("fluctara_engine")
    if not (
        callable(getattr(engine, "RustStudioTonalStream", None))
        and callable(getattr(engine, "RustStudioNoiseStream", None))
    ):
        raise RuntimeError(
            "fluctara_engine lacks Studio export streams; rebuild with: "
            "maturin develop --release --locked -m fluctara-rs/crates/fluctara-python/Cargo.toml"
        )
    required_tools = [
        os.environ.get("FLUCTARA_STUDIO_EXPORT_FFMPEG", "ffmpeg"),
        os.environ.get("FLUCTARA_STUDIO_EXPORT_TIMEOUT", "timeout"),
        "prlimit",
    ]
    if os.environ.get("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED") == "true":
        required_tools.append(os.environ.get("FLUCTARA_STUDIO_EXPORT_FFPROBE", "ffprobe"))
    missing = [tool for tool in required_tools if which_fn(tool) is None]
    if missing:
        raise RuntimeError(
            f"Studio export tests require host tools on PATH (missing: {', '.join(missing)})."
        )


class ScratchSelector(Protocol):
    """Call shape of ``select_durable_scratch_parent`` as ``choose_scratch_parent`` uses it."""

    def __call__(self, candidates: Sequence[Path], *, mountinfo: str) -> Path:
        """Return the first durable candidate or raise ``RuntimeError``."""
        ...


def choose_scratch_parent(
    *,
    state: Path,
    repo_root: Path,
    environ: Mapping[str, str],
    preflight: Callable[[], None] = preflight_studio_export_runtime,
    mountinfo_reader: Callable[[], str] = read_mountinfo,
    select: ScratchSelector = select_durable_scratch_parent,
) -> Path | None:
    """Choose the parent of the per-run scratch directory.

    Without Studio exports the system temporary directory serves (``None``). With
    exports enabled, the native streams and codec tools are checked first, a configured
    ``FLUCTARA_STUDIO_EXPORT_ROOT`` must itself be durable, and the parent is the first
    durable candidate of: the system temporary directory, the directory holding the
    ``--state`` file, and the checkout's git-ignored ``output/e2e-runtime``.

    Parameters
    ----------
    state : Path
        Resolved ``--state`` file path.
    repo_root : Path
        Backend checkout root.
    environ : Mapping[str, str]
        Process environment.
    preflight : Callable[[], None]
        Native stream and host tool check.
    mountinfo_reader : Callable[[], str]
        Mount table source.
    select : ScratchSelector
        Durable candidate selection.

    Returns
    -------
    Path | None
        Durable parent directory, or ``None`` when Studio exports are disabled.

    Raises
    ------
    RuntimeError
        If the preflight fails, the export root is volatile or no candidate is durable.
    """
    if environ.get("FLUCTARA_STUDIO_EXPORTS_ENABLED") != "true":
        return None
    preflight()
    mountinfo = mountinfo_reader()
    if export_root := environ.get("FLUCTARA_STUDIO_EXPORT_ROOT"):
        select((Path(export_root),), mountinfo=mountinfo)
    return select(
        (
            Path(tempfile.gettempdir()).resolve(),
            state.parent,
            repo_root / "output" / "e2e-runtime",
        ),
        mountinfo=mountinfo,
    )


@contextmanager
def allocate_private_scratch_dir(
    parent: Path | None, *, prefix: str = "fluctara-audio-real-"
) -> Iterator[Path]:
    """Create a 0700 per-run scratch directory and remove it unconditionally on exit."""
    if parent is not None and not parent.exists():
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent.chmod(0o700)
    run_dir = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    run_dir.chmod(0o700)
    try:
        yield run_dir
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


def _hold_renders(control: Path, marker: Path, database: str, stop: threading.Event) -> None:
    """Hold the real exclusive render guard while the control file exists.

    Browser tests create ``control`` to keep admitted renders queued, observe
    ``marker`` once the kernel guard is held, and delete ``control`` to let the
    server's own dispatcher claim the work. No queue or ledger state is written.
    """
    from fluctara.billing.resource_workers import ResourceWorkersBusy, resource_worker_guard

    while not stop.is_set():
        if not control.exists():
            time.sleep(0.05)
            continue
        try:
            with resource_worker_guard(database, exclusive=True):
                marker.touch()
                while control.exists() and not stop.is_set():
                    time.sleep(0.05)
        except ResourceWorkersBusy:
            time.sleep(0.05)
        finally:
            marker.unlink(missing_ok=True)


def _finish_shutdown(signum: int, frame: FrameType | None) -> None:
    """Allow fixture finally blocks to run when Uvicorn re-raises a handled shutdown signal."""
    raise SystemExit(0)


def run_probe(
    argv: Sequence[str],
    *,
    preflight: Callable[[], None] = preflight_studio_export_runtime,
    mountinfo_reader: Callable[[], str] = read_mountinfo,
    select: ScratchSelector = select_durable_scratch_parent,
    write: Callable[[str], object] = print,
    report: Callable[[str], object] = lambda message: print(message, file=sys.stderr),
) -> int:
    """Answer a browser suite's setup question with this harness's own checks.

    ``--preflight`` runs :func:`preflight_studio_export_runtime`; ``--durable-scratch``
    prints the first candidate :func:`select_durable_scratch_parent` accepts on the live
    mount table. The frontend suites call these instead of keeping their own copies.

    Parameters
    ----------
    argv : Sequence[str]
        Arguments after ``probe``.
    preflight, mountinfo_reader, select : Callable
        The checks, replaceable for tests.
    write, report : Callable[[str], object]
        Receive the answer and a refusal.

    Returns
    -------
    int
        0 when the check passes, 1 with the reason reported when it refuses.
    """
    parser = argparse.ArgumentParser(prog="serve_audio_runtime.py probe")
    question = parser.add_mutually_exclusive_group(required=True)
    question.add_argument("--preflight", action="store_true")
    question.add_argument("--durable-scratch", nargs="+", type=Path, metavar="CANDIDATE")
    args = parser.parse_args(argv)
    try:
        if args.preflight:
            preflight()
        else:
            write(str(select(args.durable_scratch, mountinfo=mountinfo_reader())))
    except (RuntimeError, OSError) as exc:
        report(str(exc))
        return 1
    return 0


def main() -> None:
    """Run a loopback test API and remove synthetic login state after graceful shutdown.

    ``probe`` as the first argument runs :func:`run_probe` instead of the API.
    """
    if sys.argv[1:2] == ["probe"]:
        raise SystemExit(run_probe(sys.argv[2:]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    state = args.state.resolve()
    repo_root = Path(__file__).resolve().parents[2]
    os.chdir(repo_root)
    scratch_parent = choose_scratch_parent(state=state, repo_root=repo_root, environ=os.environ)
    with allocate_private_scratch_dir(scratch_parent) as root:
        os.environ.update(
            FLUCTARA_PRODUCTION="false",
            FLUCTARA_AUTH_SECRET=secrets.token_hex(32),
            FLUCTARA_PHI_ENCRYPTION_KEY=secrets.token_hex(32),
            FLUCTARA_DB_URL=sqlite_url_for_path(f"{root}/main.db"),
            FLUCTARA_MAIL_TRANSPORT="sink",
            FLUCTARA_MAIL_ALLOW_REAL_SEND="false",
            FLUCTARA_CORS_ORIGINS="https://app.fluctara.com",
            FLUCTARA_CAPABILITY_POLICY_MODE="current",
            FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT="2026-01-01T00:00:00Z",
            FLUCTARA_AUDIO_RENDER_WORKERS="1",
            FLUCTARA_AUDIO_RENDER_WAIT_SECONDS="2",
        )
        for kind in (
            "",
            "AUTH_",
            "BILLING_",
            "MAIL_",
            "RIGHTS_",
            "DELIVERY_",
            "EVIDENCE_GRAPH_",
            "CLAIM_LIFECYCLE_",
        ):
            os.environ[f"FLUCTARA_{kind}DB_PATH"] = str(root / f"{kind.lower()}state.db")
        for key in (
            "POLAR_ACCESS_TOKEN",
            "STRIPE_SECRET_KEY",
            "FLUCTARA_BILLING_GRANTED_ACCESS",
            "FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS",
        ):
            os.environ.pop(key, None)

        import uvicorn

        from fluctara.platform.user_store_provider import get_user_store
        from fluctara.server import create_app

        password = secrets.token_urlsafe(24)
        accounts = {}
        for name in (
            "generation",
            "resources",
            "panel",
            "other",
            "recovery",
            "transition-first",
            "transition-second",
            "queue",
            "protocols",
        ):
            user = get_user_store().create_user(
                f"audio-{name}@example.test", f"Audio {name}", password
            )
            accounts[name] = {"id": user.id, "email": user.email}
        from fluctara.api.v1.audio import BinauralRequest
        from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger

        recovery_body = BinauralRequest.model_validate({"duration_s": 0.1}).model_dump(mode="json")
        recovery_intent = str(uuid4())
        recovery_digest = hashlib.sha256(
            json.dumps(
                {
                    "schema": "audio-render.v1",
                    "path": "/api/v1/audio/binaural",
                    "body": recovery_body,
                },
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode()
        ).hexdigest()
        ledger = ResourceLedger(os.environ["FLUCTARA_BILLING_DB_PATH"])
        try:
            owner = accounts["recovery"]["id"]
            now = int(time.time())
            start, end = ledger.technical_window(owner, now=now)
            ledger.reserve(
                ResourceIntent(
                    owner,
                    recovery_intent,
                    "audio_generations",
                    recovery_digest,
                    "technical-capacity.v1",
                    "FREE",
                    start,
                    end,
                    100,
                ),
                now=now,
            )
        finally:
            ledger.close()
        state.parent.mkdir(parents=True, exist_ok=True)
        control = state.with_name(state.stem + "-queue-hold")
        marker = state.with_name(state.stem + "-queue-held")
        for leftover in (control, marker):
            leftover.unlink(missing_ok=True)
        stop_holding = threading.Event()
        threading.Thread(
            target=_hold_renders,
            args=(control, marker, os.environ["FLUCTARA_BILLING_DB_PATH"], stop_holding),
            daemon=True,
        ).start()
        created = False
        try:
            with state.open("x", encoding="utf-8") as output:
                created = True
                state.chmod(0o600)
                json.dump(
                    {
                        "password": password,
                        "accounts": accounts,
                        "recovery": {"intent": recovery_intent, "body": recovery_body},
                        "queue_hold": {"control": str(control), "held": str(marker)},
                    },
                    output,
                )
            signal.signal(signal.SIGTERM, _finish_shutdown)
            signal.signal(signal.SIGINT, _finish_shutdown)
            uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")
        finally:
            stop_holding.set()
            for leftover in (control, marker):
                leftover.unlink(missing_ok=True)
            if created:
                state.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
