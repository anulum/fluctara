# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Isolated real audio browser-test API
"""Serve native audio and actual authentication with disposable account and billing stores."""

import argparse
import hashlib
import json
import os
import secrets
import signal
import tempfile
import threading
import time
from pathlib import Path
from types import FrameType
from uuid import uuid4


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


def main() -> None:
    """Run a loopback test API and remove synthetic login state after graceful shutdown."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    state = args.state.resolve()
    os.chdir(Path(__file__).resolve().parents[2])
    with tempfile.TemporaryDirectory(prefix="fluctara-audio-real-") as directory:
        root = Path(directory)
        os.environ.update(
            FLUCTARA_PRODUCTION="false",
            FLUCTARA_AUTH_SECRET=secrets.token_hex(32),
            FLUCTARA_PHI_ENCRYPTION_KEY=secrets.token_hex(32),
            FLUCTARA_DB_URL=f"sqlite:///{root}/main.db",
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
