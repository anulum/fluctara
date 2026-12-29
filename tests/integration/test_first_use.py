# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test that the objects of a process are made once
"""Threads that ask together for an object of the process all receive the same one."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import fluctara
from fluctara.first_use import made_once

HANG_S = 300
THREADS = 16

#: Public providers of the package, asked in a new process by many threads at once.
PROVIDERS = (
    "fluctara.advancedai.suite:get_suite",
    "fluctara.api.v1.sessions:get_store",
    "fluctara.clinicalcert.suite:get_suite",
    "fluctara.community.suite:get_suite",
    "fluctara.cosmic.babylon_integration:get_cgp_babylon_integration",
    "fluctara.cosmic.catalogue:get_catalogue",
    "fluctara.cosmic.provenance:get_cosmic_record_store",
    "fluctara.cosmic.realtime:get_cgp_provider",
    "fluctara.expansion.clinical_expansion_compat:get_clinical_expansion_compat_service",
    "fluctara.immersive.compat:get_immersive_compat_service",
    "fluctara.intelligence.arsis:get_arsis_service",
    "fluctara.intelligence.continuous_monitor_compat:get_continuous_monitor_compat_service",
    "fluctara.mail.provider:get_mail_transport",
    "fluctara.platform.user_store_provider:get_auth_audit_store",
    "fluctara.platform.user_store_provider:get_login_guard",
    "fluctara.platform.user_store_provider:get_mfa_attempt_guard",
    "fluctara.platform.user_store_provider:get_passkey_store",
    "fluctara.protocols.breath_pacer_compat:get_breath_pacer_compat_service",
    "fluctara.sleep.advanced_sleep_compat:get_advanced_sleep_compat_service",
    "fluctara.spaceweather.provider:shared_provider",
)

ASK_TOGETHER = """
import importlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor

THREADS = int(sys.argv[1])
sys.setswitchinterval(1e-6)
answers = {}
with ThreadPoolExecutor(THREADS) as pool:
    for provider in sys.argv[2:]:
        module, name = provider.split(":")
        ask = getattr(importlib.import_module(module), name)
        arrived = []

        def first_use(_, ask=ask, arrived=arrived):
            # A thread that sleeps at a barrier wakes too late to meet the others inside a
            # fast provider. All of them stay awake here until the last one has arrived.
            arrived.append(True)
            while len(arrived) < THREADS:
                pass
            try:
                return ask()
            except Exception as exc:
                return f"{type(exc).__name__}: {exc}"

        made = list(pool.map(first_use, range(THREADS)))
        answers[provider] = [
            len({id(one) for one in made}),
            sorted({one for one in made if isinstance(one, str)}),
        ]
print(json.dumps(answers))
"""


def _unguarded(tree: ast.Module) -> list[str]:
    """Return the functions of a module that make a module-level object without a lock."""
    found = []
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(isinstance(d, ast.Name) and d.id == "made_once" for d in function.decorator_list):
            continue
        shared = {
            name
            for statement in function.body
            if isinstance(statement, ast.Global)
            for name in statement.names
        }
        # A check inside `with <lock>:` is no direct statement of the function.
        for statement in function.body:
            if (
                isinstance(statement, ast.If)
                and isinstance(statement.test, ast.Compare)
                and isinstance(statement.test.left, ast.Name)
                and isinstance(statement.test.ops[0], ast.Is)
                and statement.test.left.id in shared
            ):
                found.append(f"{function.name}:{function.lineno}")
    return found


def test_threads_that_ask_together_receive_one_object() -> None:
    """The provider runs once although every thread arrives before the first one is ready."""
    made: list[object] = []
    together = threading.Barrier(THREADS)
    slow = threading.Event()

    @made_once
    def provider() -> object:
        """Return the shared object, slowly the first time."""
        if not made:
            slow.wait(0.05)
            made.append(object())
        return made[-1]

    def ask(_: int) -> object:
        together.wait(HANG_S)
        return provider()

    with ThreadPoolExecutor(THREADS) as pool:
        answers = list(pool.map(ask, range(THREADS)))
    assert len(made) == 1
    assert all(answer is made[0] for answer in answers)


def test_a_provider_may_reach_itself_and_keeps_its_name() -> None:
    """The thread that makes the object may ask again, and a failure frees the lock."""
    depth: list[int] = []

    @made_once
    def provider(stop: int) -> int:
        """Return how often the provider was entered."""
        depth.append(stop)
        if stop == 0:
            raise LookupError("nothing to make")
        return len(depth) if stop == 1 else provider(stop - 1)

    assert provider(3) == 3
    with pytest.raises(LookupError, match="nothing to make"):
        provider(0)
    with ThreadPoolExecutor(1) as pool:
        assert pool.submit(provider, 1).result(HANG_S) == 5
    assert provider.__name__ == "provider"
    assert provider.__doc__ == "Return how often the provider was entered."


def test_the_first_requests_after_a_start_share_every_object(tmp_path: Path) -> None:
    """A new process gives sixteen threads the same object of each public provider."""
    ended = subprocess.run(
        [sys.executable, "-c", ASK_TOGETHER, str(THREADS), *PROVIDERS],
        env={
            **os.environ,
            "FLUCTARA_DATABASE_URL": f"sqlite:///{tmp_path / 'app.db'}",
            "FLUCTARA_AUTH_DB_PATH": str(tmp_path / "auth.db"),
        },
        capture_output=True,
        text=True,
        timeout=HANG_S,
        check=True,
    )
    answers = json.loads(ended.stdout.splitlines()[-1])
    assert answers == {provider: [1, []] for provider in PROVIDERS}


def test_every_object_made_at_first_use_is_guarded() -> None:
    """No module makes an object of the process at its first use without a lock."""
    package = Path(fluctara.__file__).parent
    open_windows = {}
    for path in sorted(package.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "global " in text and " is None" in text and (found := _unguarded(ast.parse(text))):
            open_windows[path.relative_to(package).as_posix()] = found
    assert open_windows == {}
