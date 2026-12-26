# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Process-Memory Compatibility Erasure Contract and Behavioural Tests
"""Contract, drift-guard, and behavioural tests for ``CMP-COMPAT-MEMORY``.

Verifies that:
- every entry in :data:`COMPAT_MEMORY_ERASERS` resolves to a callable;
- every stateful compatibility module in ``src/fluctara`` (both module-level
  containers and lazy process-local singletons) is either declared in
  :data:`COMPAT_MEMORY_ERASERS` or explicitly classified in
  :data:`COMPAT_MEMORY_EXCLUSIONS`;
- dormant compatibility modules absent from :data:`sys.modules` are skipped
  without importing them during erasure;
- a failing eraser does not prevent later loaded erasers from running, and
  surfaces only count and failing module names (never account identifiers or
  values) while ``RightsCoordinator`` marks the component failed and retryable;
- ``CMP-BIOMETRIC`` followed by ``CMP-COMPAT-MEMORY`` never double-counts,
  verified with exact counts via public HTTP routes across all 8 overlapping
  stores;
- seeding both Alice and Bob through public HTTP routes (for all 38 router-backed
  stores, including ``/api/v1/sync``) and public Python service APIs (for the 4
  non-router service modules), erasing Alice through ``CompatMemoryRightsAdapter``,
  and reading back through public routes/APIs removes Alice's records
  (recomputing shared aggregates) while preserving Bob's. The sole HTTP-write-only
  router (``mobilecompat``, which exposes only
  ``POST /api/v3/mobile/device/{device_id}/push-token``) is seeded via HTTP and
  verified via idempotent erasure counts.
"""

from __future__ import annotations

import ast
import sys
import types
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.api.v1.privacy import router as privacy_router
from fluctara.db.models import Base
from fluctara.privacy.adapters import BiometricForgetterRightsAdapter, CompatMemoryRightsAdapter
from fluctara.privacy.compat_memory_erasure import (
    COMPAT_MEMORY_ERASERS,
    COMPAT_MEMORY_EXCLUSIONS,
    erase_compat_memory_data,
    resolve_compat_eraser,
)
from fluctara.privacy.rights import (
    ComponentStatus,
    JobStatus,
    RightsAdapter,
    RightsCoordinator,
    RightsOperation,
)
from tests.unit.privacy_rights_support import open_store, scripted_adapters

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_ROOT = _REPO_ROOT / "src" / "fluctara"


def _make_app(*routers: Any) -> FastAPI:
    """Build a minimal FastAPI app mounting ``routers`` with header-bound identity."""
    app = FastAPI()

    @app.middleware("http")
    async def _bind_user(request: Request, call_next: Any) -> Any:
        request.state.user_id = request.headers.get("X-Test-User", "anon")
        return await call_next(request)

    def _override_user(request: Request) -> str:
        return str(request.state.user_id)

    def _override_operator(request: Request) -> str:
        return str(request.state.user_id)

    app.dependency_overrides[get_current_user_id] = _override_user
    app.dependency_overrides[require_operator] = _override_operator
    for router in routers:
        app.include_router(router)
    return app


def _client(app: FastAPI, user_id: str) -> TestClient:
    """Return a TestClient authenticated as ``user_id`` against ``app``."""
    c = TestClient(app)
    c.headers["X-Test-User"] = user_id
    return c


def _erase_alice(user_id: str) -> int:
    """Run ``CompatMemoryRightsAdapter`` for ``ERASURE`` and assert completion."""
    result = CompatMemoryRightsAdapter().process(RightsOperation.ERASURE, user_id, "job-compat")
    assert result.status == ComponentStatus.COMPLETED
    assert result.action_code == "compat_memory.erased"
    return result.record_count


def _detect_stateful_globals(path: Path) -> list[str]:
    """Return module-level mutable containers or lazy singleton names found in ``path``."""
    tree = ast.parse(path.read_text("utf-8"))
    found: list[str] = []
    skip_names = {"_T", "_UserId", "_NonBoolFloat", "_NonBoolInt", "_LOCK", "_lock"}
    skip_exprs = (
        "getLogger",
        "re.compile",
        "MappingProxyType",
        "frozenset",
        "RLock(",
        "Lock(",
    )
    state_markers = (
        "dict[",
        "list[",
        "set[",
        "deque[",
        "defaultdict",
        "{}",
        "[]",
        "set()",
        "None",
        "Service",
        "Store",
        "Engine",
        "Synchronizer",
    )
    for node in tree.body:
        names: list[str] = []
        ann = ""
        val = ""
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
            ann = ast.unparse(node.annotation)
            val = ast.unparse(node.value) if node.value is not None else ""
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            val = ast.unparse(node.value)
        for name in names:
            # Export names such as "ThetaGammaCouplingService" are metadata.
            # Keep checking expressions, containers and every other binding.
            if (
                name == "__all__"
                and isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Tuple)
                and all(
                    isinstance(item, ast.Constant) and isinstance(item.value, str)
                    for item in node.value.elts
                )
            ):
                continue
            if not name.startswith("_") or name.isupper() or name in skip_names:
                continue
            combo = f"{ann} {val}"
            if any(s in combo for s in skip_exprs):
                continue
            if any(m in combo for m in state_markers):
                found.append(name)
    return found


def test_export_names_do_not_hide_runtime_state(tmp_path: Path) -> None:
    """Separate literal export metadata from a service or a mutable export list."""
    source = tmp_path / "routes.py"
    source.write_text(
        '__all__ = ("ExampleService", "ExampleStore")\n_service = ExampleService()\n',
        encoding="utf-8",
    )
    assert _detect_stateful_globals(source) == ["_service"]
    for expression in ('["ExampleService"]', "(ExampleService(),)", '("ExampleStore", [])'):
        source.write_text(f"__all__ = {expression}\n", encoding="utf-8")
        assert _detect_stateful_globals(source) == ["__all__"]


def test_every_declared_compat_eraser_resolves_and_is_unique() -> None:
    """Every entry in ``COMPAT_MEMORY_ERASERS`` is unique, importable, and callable."""
    assert len(COMPAT_MEMORY_ERASERS) == len(set(COMPAT_MEMORY_ERASERS))
    for entry in COMPAT_MEMORY_ERASERS:
        fn = resolve_compat_eraser(entry)
        assert callable(fn)


def test_resolve_and_erase_reject_malformed_or_non_callable_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Malformed or non-callable registry entries fail loudly rather than silently."""
    with pytest.raises(ValueError, match="module:function"):
        resolve_compat_eraser("missing_colon")

    fake_mod = types.ModuleType("_fake_compat_mod_noncallable")
    fake_mod.__dict__["not_callable"] = 42
    monkeypatch.setitem(sys.modules, fake_mod.__name__, fake_mod)
    with pytest.raises(TypeError, match="not callable"):
        resolve_compat_eraser(f"{fake_mod.__name__}:not_callable")

    import fluctara.privacy.compat_memory_erasure as mod

    monkeypatch.setattr(mod, "COMPAT_MEMORY_ERASERS", ("bad_entry",))
    with pytest.raises(ValueError, match="module:function"):
        erase_compat_memory_data("alice")

    monkeypatch.setattr(mod, "COMPAT_MEMORY_ERASERS", (f"{fake_mod.__name__}:not_callable",))
    with pytest.raises(TypeError, match="not callable"):
        erase_compat_memory_data("alice")


def test_all_stateful_compat_modules_are_declared_or_explicitly_excluded() -> None:
    """Every stateful compat module (containers or lazy singletons) is accounted for."""
    declared = {entry.partition(":")[0] for entry in COMPAT_MEMORY_ERASERS}
    excluded = set(COMPAT_MEMORY_EXCLUSIONS)
    assert not (declared & excluded), f"Modules both declared and excluded: {declared & excluded}"
    for mod_name, reason in COMPAT_MEMORY_EXCLUSIONS.items():
        assert reason.strip(), f"Empty exclusion reason for {mod_name}"

    unclassified: list[tuple[str, list[str]]] = []
    for path in sorted(_SRC_ROOT.rglob("*.py")):
        if path.name == "__init__.py":
            continue
        rel = path.relative_to(_REPO_ROOT / "src").with_suffix("")
        mod_name = ".".join(rel.parts)
        if "compat" not in mod_name:
            continue
        stateful = _detect_stateful_globals(path)
        if stateful and mod_name not in declared and mod_name not in excluded:
            unclassified.append((mod_name, stateful))
    assert unclassified == [], f"Unclassified stateful compat modules: {unclassified}"


def test_noncompat_route_state_has_an_erasure_authority_or_classification() -> None:
    """Catch new process-state candidates in current REST/socket ownership surfaces."""
    # Inventory sections A, B and D, verified against the live route consumers.
    classified = {
        "fluctara.api.v1.atlas": "Static body atlas catalogue.",
        "fluctara.api.v1.audio_render_queue": "Generated router objects only.",
        "fluctara.api.v1.billing": "Billing persistence is covered by CMP-BILLING.",
        "fluctara.api.v1.bodyatlas": "Static body atlas catalogue.",
        "fluctara.api.v1.cgmreports": "Stateless builder over readings in the current request.",
        "fluctara.api.v1.chakrafreq": "Static chakra frequency catalogue.",
        "fluctara.api.v1.claims": "Durable claim store handled by CMP-INTEGRITY.",
        "fluctara.api.v1.clinical": "Durable outcome tracker handled by CMP-AUXILIARY.",
        "fluctara.api.v1.cosmic": "Shared geometry and calendar calculators.",
        "fluctara.api.v1.crossmodal": "Shared namespace without per-account records.",
        "fluctara.api.v1.cymatics": "Stateless pattern computations.",
        "fluctara.api.v1.delivery": "Durable delivery store handled by CMP-INTEGRITY.",
        "fluctara.api.v1.devices": "Device readings are handled by CMP-BIOMETRIC.",
        "fluctara.api.v1.discovery": "Read-only insight helper has no route that adds sessions.",
        "fluctara.api.v1.enterprise": "Public routes operate on owner-scoped ORM stores.",
        "fluctara.api.v1.evidence_graph": "Durable evidence store handled by CMP-INTEGRITY.",
        "fluctara.api.v1.knowledgebase": "Static knowledge catalogue.",
        "fluctara.api.v1.multitenant": "Public routes operate on owner-scoped ORM stores.",
        "fluctara.api.v1.privacy": "Rights jobs and receipts handled by CMP-RIGHTS.",
        "fluctara.api.v1.scpn": "Knowledge catalogue and bridge erased by CMP-ORM.",
        "fluctara.api.v1.sessions": "Durable session data handled by CMP-AUXILIARY.",
        "fluctara.api.v1.visual": "Stateless visual safety calculator.",
        "fluctara.api.v1.webxr": "Static environments; owner sessions use the ORM.",
        "fluctara.intelligence.arsis": "ARSIS cache and side store handled by CMP-AUXILIARY.",
        "fluctara.ws.backplane": "Current process routing and connection state.",
        "fluctara.ws.devices": "Device readings are handled by CMP-BIOMETRIC.",
        "fluctara.ws.evs": "Open transport sockets only.",
        "fluctara.ws.group_session": "Active client connections and a DB-session factory.",
        "fluctara.ws.lazarus": "DB-session factory only.",
        "fluctara.ws.scpn": "DB-session factory only.",
    }
    declared = {entry.partition(":")[0] for entry in COMPAT_MEMORY_ERASERS}
    assert not declared & classified.keys(), "Registry entries supersede older classifications."

    paths = [
        *(_SRC_ROOT / "api" / "v1").rglob("*.py"),
        *(_SRC_ROOT / "ws").rglob("*.py"),
        _SRC_ROOT / "advancedai" / "suite.py",
        _SRC_ROOT / "intelligence" / "arsis.py",
        _SRC_ROOT / "sacredgeometry" / "accounts.py",
    ]
    unclassified: dict[str, list[str]] = {}
    for source in sorted(paths):
        module = ".".join(source.relative_to(_REPO_ROOT / "src").with_suffix("").parts)
        if source.name == "__init__.py" or "compat" in module:
            continue
        if module in declared or module in classified:
            continue
        stateful = _detect_stateful_globals(source)
        if stateful:
            unclassified[module] = stateful
    assert not unclassified, f"Unclassified non-compat state: {unclassified}"


def test_empty_noncompat_erasers_leave_their_stores_cold(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve the real registered hooks without filling any of their empty caches."""
    empty: dict[str, tuple[str, object]] = {
        "fluctara.advancedai.suite": ("_instance", None),
        "fluctara.api.v1.advancedai": ("_inmem", None),
        "fluctara.api.v1.braincoach": ("_coach", None),
        "fluctara.api.v1.educational": ("_edu", None),
        "fluctara.api.v1.entrainment": ("_sessions", {}),
        "fluctara.api.v1.immersive": ("_inmem", None),
        "fluctara.api.v1.intelligence": ("_optimizer", None),
        "fluctara.sacredgeometry.accounts": ("_visualizers", {}),
        "fluctara.ws.breath_pacer": ("_engine", None),
    }
    for module_name, (attribute, value) in empty.items():
        entry = f"{module_name}:erase_user_data"
        assert entry in COMPAT_MEMORY_ERASERS
        erase = resolve_compat_eraser(entry)
        module = sys.modules[module_name]
        monkeypatch.setattr(module, attribute, value)
        assert erase("cold-erasure-subject") == 0
        assert getattr(module, attribute) is value


def test_dormant_compat_module_is_not_imported_during_erasure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pure process-memory modules absent from ``sys.modules`` are skipped without import."""
    target = "fluctara.api.v1.mobilecompat"
    monkeypatch.delitem(sys.modules, target, raising=False)
    counts = erase_compat_memory_data("alice-dormant")
    assert counts[f"{target}:erase_user_data"] == 0
    assert target not in sys.modules


def test_failing_eraser_still_erases_later_stores_and_raises(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A failing eraser never blocks later stores; coordinator records failed + retryable."""
    from fluctara.api.v1 import contentcompat
    from fluctara.privacy import compat_memory_erasure as mod

    alice_id, bob_id = "alice-fail-iso", "bob-fail-iso"
    app = _make_app(contentcompat.router)
    alice, bob = _client(app, alice_id), _client(app, bob_id)

    failing_mod = types.ModuleType("_fake_failing_compat_eraser")

    def _always_fail(user_id: str) -> int:
        raise ValueError(f"secret-boom-for-{user_id}")

    failing_mod.__dict__["erase_user_data"] = _always_fail
    monkeypatch.setitem(sys.modules, failing_mod.__name__, failing_mod)
    monkeypatch.setattr(
        mod,
        "COMPAT_MEMORY_ERASERS",
        (
            f"{failing_mod.__name__}:erase_user_data",
            "fluctara.api.v1.contentcompat:erase_user_data",
        ),
    )

    try:
        assert alice.post(f"/api/v3/content/favorites/{alice_id}/sleep_deep_01").status_code == 200
        assert bob.post(f"/api/v3/content/favorites/{bob_id}/sleep_deep_01").status_code == 200

        # Direct call raises RuntimeError naming only the failing module (never user_id/values),
        # while still sweeping contentcompat after the failing entry.
        with pytest.raises(RuntimeError) as exc_info:
            erase_compat_memory_data(alice_id)
        msg = str(exc_info.value)
        assert failing_mod.__name__ in msg
        assert "1 module(s)" in msg
        assert alice_id not in msg
        assert "secret-boom" not in msg
        assert alice.get(f"/api/v3/content/favorites/{alice_id}").json()["favorites"] == []
        assert len(bob.get(f"/api/v3/content/favorites/{bob_id}").json()["favorites"]) == 1

        # Re-seed Alice and run through RightsCoordinator: component marked failed & retryable,
        # receipt stays value-free, and the later store is still cleared.
        assert alice.post(f"/api/v3/content/favorites/{alice_id}/sleep_deep_01").status_code == 200
        adapters: list[RightsAdapter] = [
            CompatMemoryRightsAdapter() if a.component_id == "CMP-COMPAT-MEMORY" else a
            for a in scripted_adapters()
        ]
        coordinator = RightsCoordinator(open_store(tmp_path / "rights_fail.db"), adapters)
        job = coordinator.create_job(alice_id, RightsOperation.ERASURE, "idem-fail-iso")
        outcome = coordinator.run_job(alice_id, str(job["job_id"]))
        assert outcome is not None
        receipt = outcome.receipt
        assert receipt["status"] == JobStatus.PARTIAL.value
        comp = next(
            row for row in receipt["components"] if row["component_id"] == "CMP-COMPAT-MEMORY"
        )
        assert comp["component_status"] == ComponentStatus.FAILED.value
        assert comp["retryable"] is True
        assert alice_id not in str(receipt)
        assert "secret-boom" not in str(receipt)
        assert alice.get(f"/api/v3/content/favorites/{alice_id}").json()["favorites"] == []
        assert len(bob.get(f"/api/v3/content/favorites/{bob_id}").json()["favorites"]) == 1
    finally:
        contentcompat.erase_user_data(alice_id)
        contentcompat.erase_user_data(bob_id)


def test_compat_memory_adapter_is_not_applicable_outside_erasure() -> None:
    """Non-erasure operations report ``NOT_APPLICABLE`` with ``compat_memory.no_action``."""
    adapter = CompatMemoryRightsAdapter()
    for op in (
        RightsOperation.ACCESS,
        RightsOperation.PORTABILITY,
        RightsOperation.WITHDRAWAL,
        RightsOperation.RESTRICTION,
    ):
        res = adapter.process(op, "alice", "job-na")
        assert (res.status, res.action_code) == (
            ComponentStatus.NOT_APPLICABLE,
            "compat_memory.no_action",
        )


def test_contentcompat_erasure_recomputes_catalogue_ratings_and_keeps_bob() -> None:
    """Erasing Alice from ``contentcompat`` restores Bob's rating average and keeps his data."""
    from fluctara.api.v1 import contentcompat

    app = _make_app(contentcompat.router)
    alice_id, bob_id = "alice-cnt", "bob-cnt"
    alice, bob = _client(app, alice_id), _client(app, bob_id)
    try:
        orig_item = bob.get("/api/v3/content/item/sleep_deep_01").json()
        orig_count = int(orig_item["rating_count"])
        orig_rating = float(orig_item["rating"])

        assert alice.post(f"/api/v3/content/favorites/{alice_id}/sleep_deep_01").status_code == 200
        assert bob.post(f"/api/v3/content/favorites/{bob_id}/sleep_deep_01").status_code == 200
        assert (
            alice.post(
                "/api/v3/content/playlists",
                json={"title": "Alice List", "content_ids": ["sleep_deep_01"]},
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v3/content/playlists",
                json={"title": "Bob List", "content_ids": ["sleep_deep_01"]},
            ).status_code
            == 200
        )
        assert (
            alice.post(
                "/api/v3/content/play",
                json={
                    "content_id": "sleep_deep_01",
                    "completed": True,
                    "duration_listened": 10,
                    "rating": 1,
                },
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v3/content/play",
                json={
                    "content_id": "sleep_deep_01",
                    "completed": True,
                    "duration_listened": 20,
                    "rating": 5,
                },
            ).status_code
            == 200
        )
        before_erase = bob.get("/api/v3/content/item/sleep_deep_01").json()
        assert int(before_erase["rating_count"]) == orig_count + 2

        # 1 favourite + 1 playlist + 1 play history + 1 played id + 1 rating = 5
        assert _erase_alice(alice_id) == 5
        assert contentcompat.erase_user_data(alice_id) == 0

        # Public routes show Alice empty, Bob intact, and rating recomputed without Alice's vote
        assert alice.get(f"/api/v3/content/favorites/{alice_id}").json()["favorites"] == []
        assert alice.get(f"/api/v3/content/playlists/{alice_id}").json()["playlists"] == []
        assert len(bob.get(f"/api/v3/content/favorites/{bob_id}").json()["favorites"]) == 1
        assert len(bob.get(f"/api/v3/content/playlists/{bob_id}").json()["playlists"]) == 1
        after_erase = bob.get("/api/v3/content/item/sleep_deep_01").json()
        assert int(after_erase["rating_count"]) == orig_count + 1
        expected_rating = round((orig_rating * orig_count + 5) / (orig_count + 1), 2)
        assert float(after_erase["rating"]) == pytest.approx(expected_rating, abs=0.01)
    finally:
        contentcompat.erase_user_data(alice_id)
        contentcompat.erase_user_data(bob_id)


def test_communitycompat_erasure_never_takes_a_download_count_below_zero() -> None:
    """A library entry whose share is gone, or whose count is already zero, is erased safely."""
    from fluctara.api.v1 import communitycompat

    user, live, missing = "uncount-user", "uncount-live", "uncount-missing"
    communitycompat._protocols[live] = {"protocol_id": live, "creator_id": "other", "downloads": 0}
    communitycompat._user_libraries[user] = [missing, live]
    try:
        assert communitycompat.erase_user_data(user) == 2
        assert communitycompat._protocols[live]["downloads"] == 0
        assert user not in communitycompat._user_libraries
    finally:
        communitycompat._protocols.pop(live, None)
        communitycompat._user_libraries.pop(user, None)


def test_communitycompat_erasure_recomputes_social_likes_ratings_chat_and_keeps_bob() -> None:
    """Erasing Alice from ``communitycompat`` cleans profiles, follows, protocols, and chat."""
    from fluctara.api.v1 import communitycompat

    app = _make_app(communitycompat.router)
    alice_id, bob_id = "alice-com", "bob-com"
    alice, bob = _client(app, alice_id), _client(app, bob_id)
    try:
        assert (
            alice.post("/api/v3/community/profile", json={"display_name": "Alice"}).status_code
            == 200
        )
        assert (
            bob.post("/api/v3/community/profile", json={"display_name": "Bob"}).status_code == 200
        )
        assert (
            alice.post(f"/api/v3/community/profile/{alice_id}/follow/{bob_id}").status_code == 200
        )
        assert bob.post(f"/api/v3/community/profile/{bob_id}/follow/{alice_id}").status_code == 200

        alice_pid = alice.post(
            "/api/v3/community/marketplace/share",
            json={
                "name": "Alice Proto",
                "description": "Alice focus protocol description",
                "goal": "focus",
                "parameters": {},
                "visibility": "public",
            },
        ).json()["protocol"]["protocol_id"]
        bob_pid = bob.post(
            "/api/v3/community/marketplace/share",
            json={
                "name": "Bob Proto",
                "description": "Bob focus protocol description",
                "goal": "focus",
                "parameters": {},
                "visibility": "public",
            },
        ).json()["protocol"]["protocol_id"]

        assert (
            bob.post(f"/api/v3/community/marketplace/protocol/{alice_pid}/download").status_code
            == 200
        )
        assert (
            alice.post(f"/api/v3/community/marketplace/protocol/{bob_pid}/download").status_code
            == 200
        )
        assert (
            alice.post(f"/api/v3/community/marketplace/protocol/{bob_pid}/like").status_code == 200
        )
        assert bob.post(f"/api/v3/community/marketplace/protocol/{bob_pid}/like").status_code == 200
        assert (
            alice.post(
                f"/api/v3/community/marketplace/protocol/{bob_pid}/rate", json={"rating": 1.0}
            ).status_code
            == 200
        )
        assert (
            bob.post(
                f"/api/v3/community/marketplace/protocol/{bob_pid}/rate", json={"rating": 5.0}
            ).status_code
            == 200
        )

        alice_sid = alice.post(
            "/api/v3/community/sessions",
            json={
                "title": "Alice Room",
                "description": "Alice guided room",
                "mode": "guided",
                "protocol": {"name": "alpha"},
            },
        ).json()["session"]["session_id"]
        bob_sid = bob.post(
            "/api/v3/community/sessions",
            json={
                "title": "Bob Room",
                "description": "Bob guided room",
                "mode": "guided",
                "protocol": {"name": "alpha"},
            },
        ).json()["session"]["session_id"]
        assert alice.post(f"/api/v3/community/sessions/{bob_sid}/join", json={}).status_code == 200
        assert (
            alice.post(
                f"/api/v3/community/sessions/{bob_sid}/chat", json={"content": "hi"}
            ).status_code
            == 200
        )
        assert (
            bob.post(
                f"/api/v3/community/sessions/{bob_sid}/chat", json={"content": "bob msg"}
            ).status_code
            == 200
        )

        alice_cid = alice.post(
            "/api/v3/community/challenges",
            json={
                "title": "Alice Chal",
                "description": "Alice challenge description",
                "challenge_type": "community",
                "goal_value": 5,
                "duration_days": 7,
            },
        ).json()["challenge"]["challenge_id"]
        bob_cid = bob.post(
            "/api/v3/community/challenges",
            json={
                "title": "Bob Chal",
                "description": "Bob challenge description",
                "challenge_type": "community",
                "goal_value": 5,
                "duration_days": 7,
            },
        ).json()["challenge"]["challenge_id"]
        assert alice.post(f"/api/v3/community/challenges/{bob_cid}/join").status_code == 200

        assert _erase_alice(alice_id) == 12
        assert communitycompat.erase_user_data(alice_id) == 0

        # Public route checks
        assert bob.get(f"/api/v3/community/profile/{alice_id}").status_code == 404
        bob_prof = bob.get(f"/api/v3/community/profile/{bob_id}").json()
        assert bob_prof["followers"] == 0
        assert bob_prof["following"] == 0
        assert bob.get(f"/api/v3/community/marketplace/protocol/{alice_pid}").status_code == 404
        bob_proto = bob.get(f"/api/v3/community/marketplace/protocol/{bob_pid}").json()
        assert bob_proto["likes"] == 1
        assert bob_proto["downloads"] == 0
        assert bob_proto["rating_count"] == 1
        assert bob_proto["rating"] == 5.0
        assert bob.get(f"/api/v3/community/sessions/{alice_sid}").status_code == 404
        bob_chat = bob.get(f"/api/v3/community/sessions/{bob_sid}/chat").json()["messages"]
        assert [m["content"] for m in bob_chat] == ["bob msg"]
        assert bob.get(f"/api/v3/community/challenges/{alice_cid}").status_code == 404
        bob_chal = bob.get(f"/api/v3/community/challenges/{bob_cid}").json()
        assert bob_chal["participant_count"] == 0
    finally:
        communitycompat.erase_user_data(alice_id)
        communitycompat.erase_user_data(bob_id)


def test_cloud_collab_gamification_marketplace_compat_erasure_via_public_routes() -> None:
    """Cloud, collab-msg, gamification, and marketplace compat erase Alice cleanly and keep Bob."""
    from fluctara.api.v1 import (
        cloudcompat,
        collabmsgcompat,
        gamificationcompat,
        marketplacecompat,
    )

    app = _make_app(
        cloudcompat.router,
        collabmsgcompat.router,
        gamificationcompat.router,
        marketplacecompat.router,
    )
    alice_id, bob_id = "alice-ccgm", "bob-ccgm"
    alice, bob = _client(app, alice_id), _client(app, bob_id)
    try:
        # 1. cloudcompat
        assert alice.post("/api/v3/cloud/login", json={"email": "a@example.com"}).status_code == 200
        assert bob.post("/api/v3/cloud/login", json={"email": "b@example.com"}).status_code == 200
        assert (
            alice.post(
                "/api/v3/cloud/backup", json={"session_id": "s1", "session_data": {"k": 1}}
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v3/cloud/backup", json={"session_id": "s2", "session_data": {"k": 2}}
            ).status_code
            == 200
        )
        alice_cp = alice.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "AP",
                "description": "d",
                "goal": "focus",
                "parameters": {},
                "privacy": "public",
            },
        ).json()["protocol_id"]
        bob_cp = bob.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "BP",
                "description": "d",
                "goal": "focus",
                "parameters": {},
                "privacy": "public",
            },
        ).json()["protocol_id"]
        assert (
            alice.post(
                "/api/v3/cloud/protocols/rate", json={"protocol_id": bob_cp, "rating": 2}
            ).status_code
            == 200
        )
        pre_rate = bob.post(
            "/api/v3/cloud/protocols/rate", json={"protocol_id": bob_cp, "rating": 4}
        )
        assert pre_rate.status_code == 200
        assert pre_rate.json()["rating_count"] == 2
        assert pre_rate.json()["average_rating"] == 3.0

        # 2. collabmsgcompat
        pub_ch = bob.post(
            "/api/v3/collab-msg/channels", json={"name": "pub", "channel_type": "public"}
        ).json()["id"]
        dm_ch = alice.post(
            "/api/v3/collab-msg/channels",
            json={"name": "dm", "channel_type": "direct", "members": [bob_id]},
        ).json()["id"]
        priv_ch = bob.post(
            "/api/v3/collab-msg/channels",
            json={"name": "priv", "channel_type": "private", "members": [alice_id]},
        ).json()["id"]
        assert alice.post(f"/api/v3/collab-msg/channels/{pub_ch}/join").status_code == 200
        alice_mid = alice.post(
            f"/api/v3/collab-msg/channels/{pub_ch}/messages", json={"content": "alice hi"}
        ).json()["id"]
        bob_mid = bob.post(
            f"/api/v3/collab-msg/channels/{pub_ch}/messages", json={"content": "bob hi"}
        ).json()["id"]
        assert alice.post(f"/api/v3/collab-msg/messages/{alice_mid}/pin").status_code == 200
        assert (
            alice.post(
                f"/api/v3/collab-msg/messages/{bob_mid}/reactions", json={"emoji": "👍"}
            ).status_code
            == 200
        )
        assert (
            alice.post("/api/v3/collab-msg/presence", json={"status": "online"}).status_code == 200
        )
        assert alice.post(f"/api/v3/collab-msg/channels/{pub_ch}/typing").status_code == 200
        assert (
            alice.post(
                "/api/v3/collab-msg/notifications", json={"channel_id": pub_ch, "level": "all"}
            ).status_code
            == 200
        )

        # 3. gamificationcompat
        assert alice.post(f"/api/v3/gamification/streak/update/{alice_id}").status_code == 200
        assert bob.post(f"/api/v3/gamification/streak/update/{bob_id}").status_code == 200
        assert (
            alice.post(
                "/api/v3/gamification/leaderboard/update",
                json={"user_id": alice_id, "username": "AliceLB"},
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v3/gamification/leaderboard/update",
                json={"user_id": bob_id, "username": "BobLB"},
            ).status_code
            == 200
        )
        assert (
            alice.post(
                "/api/v3/gamification/leaderboard/friends/add",
                json={"user_id": alice_id, "friend_id": bob_id},
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v3/gamification/leaderboard/friends/add",
                json={"user_id": bob_id, "friend_id": alice_id},
            ).status_code
            == 200
        )
        assert bob.get(f"/api/v3/gamification/leaderboard/friends/{bob_id}").json()["total"] == 2
        g_chal = bob.post(
            "/api/v3/gamification/challenges/create", json={"template_index": 0}
        ).json()["challenge_id"]
        assert (
            alice.post(
                f"/api/v3/gamification/challenges/{g_chal}/join", json={"user_id": alice_id}
            ).status_code
            == 200
        )

        # 4. marketplacecompat
        alice_dev = alice.post(
            "/api/v3/marketplace/developers", json={"display_name": "AliceDev"}
        ).json()["id"]
        bob_dev = bob.post(
            "/api/v3/marketplace/developers", json={"display_name": "BobDev"}
        ).json()["id"]
        alice_plug = alice.post(
            "/api/v3/marketplace/plugins",
            json={
                "developer_id": alice_dev,
                "name": "APlug",
                "slug": "alice-plug-erase",
                "category": "audio",
                "pricing": "free",
                "version": "1.0.0",
            },
        ).json()["id"]
        bob_plug = bob.post(
            "/api/v3/marketplace/plugins",
            json={
                "developer_id": bob_dev,
                "name": "BPlug",
                "slug": "bob-plug-keep",
                "category": "audio",
                "pricing": "free",
                "version": "1.0.0",
            },
        ).json()["id"]
        assert alice.post(f"/api/v3/marketplace/plugins/{bob_plug}/install").status_code == 200
        assert bob.post(f"/api/v3/marketplace/plugins/{bob_plug}/install").status_code == 200
        assert (
            alice.post(
                f"/api/v3/marketplace/plugins/{bob_plug}/reviews",
                json={"rating": 1, "title": "t", "body": "b"},
            ).status_code
            == 200
        )
        assert (
            bob.post(
                f"/api/v3/marketplace/plugins/{bob_plug}/reviews",
                json={"rating": 5, "title": "t", "body": "b"},
            ).status_code
            == 200
        )

        assert _erase_alice(alice_id) == 21

        # Verify cloudcompat via public routes only (re-rating Bob confirms Alice's rating is gone)
        assert alice.get("/api/v3/cloud/status").json()["logged_in"] is False
        assert bob.get("/api/v3/cloud/status").json()["logged_in"] is True
        assert len(bob.get("/api/v3/cloud/backups").json()["backups"]) == 1
        browsed_ids = [
            p["protocol_id"] for p in bob.get("/api/v3/cloud/protocols/browse").json()["protocols"]
        ]
        assert alice_cp not in browsed_ids and bob_cp in browsed_ids
        post_rate = bob.post(
            "/api/v3/cloud/protocols/rate", json={"protocol_id": bob_cp, "rating": 4}
        )
        assert post_rate.status_code == 200
        assert post_rate.json()["rating_count"] == 1
        assert post_rate.json()["average_rating"] == 4.0

        # Verify collabmsgcompat via public routes only
        assert bob.get(f"/api/v3/collab-msg/channels/{dm_ch}").status_code == 404
        assert bob.get(f"/api/v3/collab-msg/channels/{priv_ch}").status_code == 200
        msgs = bob.get(f"/api/v3/collab-msg/channels/{pub_ch}/messages").json()["messages"]
        assert [m["content"] for m in msgs] == ["bob hi"]
        assert msgs[0]["reactions"] == {}
        assert bob.get(f"/api/v3/collab-msg/channels/{pub_ch}/typing").json()["typing_users"] == []
        assert alice.get(f"/api/v3/collab-msg/notifications/{alice_id}").json()["count"] == 0

        # Verify gamificationcompat via public routes only (leaderboard + friend list + challenge)
        lb = bob.get("/api/v3/gamification/leaderboard/global")
        assert lb.status_code == 200
        lb_names = [row["username"] for row in lb.json()["entries"]]
        assert "BobLB" in lb_names and "AliceLB" not in lb_names
        friends_after = bob.get(f"/api/v3/gamification/leaderboard/friends/{bob_id}").json()
        assert friends_after["total"] == 1
        assert [row["username"] for row in friends_after["entries"]] == ["BobLB"]

        # Verify marketplacecompat via public routes only
        assert bob.get(f"/api/v3/marketplace/developers/{alice_dev}").status_code == 404
        assert bob.get(f"/api/v3/marketplace/plugins/{alice_plug}").status_code == 404
        bob_p = bob.get(f"/api/v3/marketplace/plugins/{bob_plug}").json()
        assert bob_p["install_count"] == 1
        assert bob_p["rating_count"] == 1
        assert bob_p["avg_rating"] == 5.0
    finally:
        for mod in (cloudcompat, collabmsgcompat, gamificationcompat, marketplacecompat):
            mod.erase_user_data(alice_id)
            mod.erase_user_data(bob_id)


def _analytics_history(client: TestClient, user_id: str) -> list[dict[str, Any]]:
    """Read every session that the history window of the account's plan shows."""
    reply = client.get(
        f"/api/v3/analytics/sessions/history/{user_id}", params={"time_range": "all_time"}
    )
    assert reply.status_code == 200
    body = reply.json()
    assert body["time_range"] == "all_time"
    sessions: list[dict[str, Any]] = body["sessions"]
    return sessions


def test_no_double_counting_between_biometric_and_compat_memory_components(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``CMP-BIOMETRIC`` followed by ``CMP-COMPAT-MEMORY`` counts every datum exactly once.

    All 8 overlapping compatibility stores are seeded and read back exclusively
    through public HTTP routes with a real ``PUR-BIOMETRIC`` consent grant.
    """
    from fluctara.api.v1 import (
        aicompat,
        aicontentcompat,
        aigencompat,
        multiprotocolentrainmentcompat,
        vibranaentrainmentcompat,
        xrcompat,
    )
    from fluctara.api.v1.advancedaicompat import routes as adv_routes
    from fluctara.api.v1.advancedaicompat import state as adv_state
    from fluctara.api.v1.analyticscompat import routes as ana_routes
    from fluctara.api.v1.analyticscompat import state as ana_state

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "nodbl_rights.db"))
    reset_rights_store()

    alice_id, bob_id = "alice-nodbl", "bob-nodbl"
    app = _make_app(
        privacy_router,
        multiprotocolentrainmentcompat.router,
        vibranaentrainmentcompat.router,
        aicompat.router,
        aicontentcompat.router,
        aigencompat.router,
        adv_routes.router,
        ana_routes.router,
        xrcompat.router,
    )
    alice, bob = _client(app, alice_id), _client(app, bob_id)

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)

    ids: dict[str, dict[str, str]] = {alice_id: {}, bob_id: {}}
    # The free plan shows the sessions of the last days, so the session is one of today.
    started = datetime.now(UTC) - timedelta(hours=1)
    try:
        # Seed all 8 overlapping stores strictly via public HTTP routes for Alice and Bob
        for c, uid in ((alice, alice_id), (bob, bob_id)):
            assert (
                c.post(
                    "/api/v1/privacy/consent",
                    json={"purpose": "PUR-BIOMETRIC", "granted": True},
                ).status_code
                == 200
            )
            # 1. multiprotocolentrainmentcompat: bio=1 (hrv), compat=2 (session + sync)
            assert (
                c.post(
                    "/api/v2/phase14/biofeedback", json={"source": "hrv", "value": 55.0}
                ).status_code
                == 200
            )
            assert (
                c.post("/api/v2/phase14/sync/mode", json={"mode": "phase_locked"}).status_code
                == 200
            )

            # 2. vibranaentrainmentcompat: bio=1 (last_visual_params), compat=1 (state)
            assert (
                c.post(
                    "/api/v2/vibrana-entrainment/configure",
                    json={"sync_mode": "phase_locked", "harmonic_divisor": 4},
                ).status_code
                == 200
            )
            assert (
                c.post(
                    "/api/v2/vibrana-entrainment/sync/audio-biometric",
                    json={
                        "audio": {"audio_freq": 10.0, "coherence": 0.6, "amplitude": 0.5},
                        "biometrics": {"hrv_rmssd": 55.0},
                    },
                ).status_code
                == 200
            )

            # 3. aicompat: bio=2 (active session + 1 goal_history score), compat=1 (profile)
            ai_ended_sid = c.post(
                "/api/v3/ai/session/start",
                json={"goal": "focus", "initial_biometrics": {"heart_rate": 70.0}},
            ).json()["session_id"]
            assert (
                c.post(
                    "/api/v3/ai/session/end",
                    json={
                        "session_id": ai_ended_sid,
                        "final_biometrics": {"heart_rate": 68.0},
                        "user_rating": 4.5,
                    },
                ).status_code
                == 200
            )
            ids[uid]["ai_sid"] = c.post(
                "/api/v3/ai/session/start",
                json={"goal": "focus", "initial_biometrics": {"heart_rate": 72.0}},
            ).json()["session_id"]

            # 4. aicontentcompat: bio=1 (biometric script), compat=1 (plain script)
            bio_cid = c.post(
                "/api/v5/ai-content/generate",
                json={
                    "intent": "stress_relief",
                    "biometric_context": {"heart_rate": 95.0, "stress_index": 80.0},
                },
            ).json()["content_id"]
            plain_cid = c.post(
                "/api/v5/ai-content/generate",
                json={"intent": "focus"},
            ).json()["content_id"]
            ids[uid]["bio_cid"] = bio_cid
            ids[uid]["plain_cid"] = plain_cid

            # 5. aigencompat: bio=1 (heart_rate metric), compat=2 (blueprint + outcome)
            bp_id = c.post("/api/v3/ai-gen/generate", json={"goal": "focus"}).json()["blueprint_id"]
            ids[uid]["bp_id"] = bp_id
            assert (
                c.post(
                    "/api/v3/ai-gen/outcomes",
                    json={
                        "blueprint_id": bp_id,
                        "rating": 4,
                        "metrics": {"heart_rate": 72.0, "calm": 4.0},
                    },
                ).status_code
                == 200
            )

            # 6. advancedaicompat: bio=1 (outcome biometrics),
            #    compat=5 (birth_date + 1 outcome + 1 pattern + 2 chat messages)
            assert (
                c.post(
                    "/api/v3/advanced-ai/biorhythm/set-birthdate",
                    json={"user_id": uid, "birth_date": "1990-05-10"},
                ).status_code
                == 200
            )
            assert (
                c.post(
                    "/api/v3/advanced-ai/learn/session",
                    json={
                        "user_id": uid,
                        "goal": "focus",
                        "protocol": "alpha",
                        "effectiveness": 85.0,
                        "duration": 20,
                        "biometrics": {"hrv": 60.0},
                    },
                ).status_code
                == 200
            )
            assert (
                c.post(
                    "/api/v3/advanced-ai/coach/chat",
                    json={"user_id": uid, "message": "hi"},
                ).status_code
                == 200
            )

            # 7. analyticscompat: bio=1 (session biometrics), compat=2 (session + goal)
            assert (
                c.post(
                    "/api/v3/analytics/sessions/record",
                    json={
                        "user_id": uid,
                        "protocol_type": "alpha",
                        "started_at": started.isoformat(),
                        "ended_at": (started + timedelta(minutes=20)).isoformat(),
                        "duration_seconds": 1200,
                        "biometrics": {"hrv": 50.0},
                    },
                ).status_code
                == 200
            )
            assert (
                c.post(
                    "/api/v3/analytics/goals",
                    json={
                        "user_id": uid,
                        "goal_type": "sessions_per_week",
                        "target_value": 5.0,
                        "unit": "sessions",
                        "target_date": "2026-12-31T00:00:00Z",
                    },
                ).status_code
                == 200
            )

            # 8. xrcompat: bio=1 (eye fixation), compat=3 (XR session + hosted room + membership)
            xr_sid = c.post(
                "/api/v3/xr/session/start",
                json={"environment": "forest_glade", "duration_minutes": 20},
            ).json()["session_id"]
            ids[uid]["xr_sid"] = xr_sid
            assert (
                c.post(
                    "/api/v3/xr/eye-tracking/record",
                    json={"session_id": xr_sid, "fixations": [{"duration_ms": 200.0}]},
                ).status_code
                == 200
            )
            xr_room = c.post(
                "/api/v3/xr/social/room/create",
                json={"name": f"XR-{uid}", "max_participants": 4},
            ).json()["room_id"]
            ids[uid]["xr_room"] = xr_room

        assert len(_analytics_history(alice, alice_id)) == 1
        bob_history = _analytics_history(bob, bob_id)
        assert len(bob_history) == 1

        # Bob hosts a second room Alice does not join, and Alice joins Bob's first room.
        bob_solo_xr_room = bob.post(
            "/api/v3/xr/social/room/create",
            json={"name": "XR-BobSolo", "max_participants": 4},
        ).json()["room_id"]
        assert (
            alice.post(f"/api/v3/xr/social/room/{ids[bob_id]['xr_room']}/join").status_code == 200
        )

        with sessionmaker(bind=engine)() as db:
            bio_res = BiometricForgetterRightsAdapter(db).process(
                RightsOperation.ERASURE, alice_id, "job-nodbl"
            )
            compat_res = CompatMemoryRightsAdapter().process(
                RightsOperation.ERASURE, alice_id, "job-nodbl"
            )
            assert bio_res.status == ComponentStatus.COMPLETED
            assert compat_res.status == ComponentStatus.COMPLETED
            # Exact counts across the 8 overlapping stores:
            # bio: 1 (phase14) + 1 (vibrana) + 2 (aicompat) + 1 (aicontent)
            #    + 1 (aigen) + 1 (adv) + 1 (ana) + 1 (xr) = 9
            assert bio_res.record_count == 9
            # compat: 2 (phase14) + 1 (vibrana) + 1 (aicompat) + 1 (aicontent)
            #       + 2 (aigen) + 5 (adv) + 2 (ana) + 3 (xr) = 17
            assert compat_res.record_count == 17
            assert bio_res.record_count + compat_res.record_count == 26

            # Re-running both BEFORE lazy-creating GET probes returns 0 everywhere
            assert (
                BiometricForgetterRightsAdapter(db)
                .process(RightsOperation.ERASURE, alice_id, "job-nodbl-2")
                .record_count
                == 0
            )
            assert (
                CompatMemoryRightsAdapter()
                .process(RightsOperation.ERASURE, alice_id, "job-nodbl-2")
                .record_count
                == 0
            )

        # Public HTTP read-backs: Alice cleared/reset and Bob intact on all 8 overlapping stores
        assert alice.get("/api/v2/phase14/sync/status").json()["mode"] != "phase_locked"
        assert bob.get("/api/v2/phase14/sync/status").json()["mode"] == "phase_locked"

        alice_vib = alice.get("/api/v2/vibrana-entrainment/status").json()["state"]
        bob_vib = bob.get("/api/v2/vibrana-entrainment/status").json()["state"]
        assert (alice_vib["sync_mode"], alice_vib["harmonic_divisor"]) == ("harmonic", 2)
        assert (bob_vib["sync_mode"], bob_vib["harmonic_divisor"]) == ("phase_locked", 4)

        assert (
            alice.get(f"/api/v3/ai/session/{ids[alice_id]['ai_sid']}/status").json()["active"]
            is False
        )
        assert (
            bob.get(f"/api/v3/ai/session/{ids[bob_id]['ai_sid']}/status").json()["active"] is True
        )
        assert alice.get(f"/api/v3/ai/profile/{alice_id}").json()["session_count"] == 0
        assert bob.get(f"/api/v3/ai/profile/{bob_id}").json()["session_count"] == 1

        assert (
            alice.get(f"/api/v5/ai-content/content/{ids[alice_id]['bio_cid']}").status_code == 404
        )
        assert (
            alice.get(f"/api/v5/ai-content/content/{ids[alice_id]['plain_cid']}").status_code == 404
        )
        assert bob.get(f"/api/v5/ai-content/content/{ids[bob_id]['bio_cid']}").status_code == 200
        assert bob.get(f"/api/v5/ai-content/content/{ids[bob_id]['plain_cid']}").status_code == 200

        assert alice.get("/api/v3/ai-gen/blueprints").json()["blueprints"] == []
        assert len(bob.get("/api/v3/ai-gen/blueprints").json()["blueprints"]) == 1
        assert alice.get("/api/v3/ai-gen/outcomes").json()["outcomes"] == []
        assert len(bob.get("/api/v3/ai-gen/outcomes").json()["outcomes"]) == 1

        assert alice.get(f"/api/v3/advanced-ai/biorhythm/{alice_id}").status_code == 404
        assert bob.get(f"/api/v3/advanced-ai/biorhythm/{bob_id}").status_code == 200
        assert alice.get(f"/api/v3/advanced-ai/coach/history/{alice_id}").json()["history"] == []
        assert len(bob.get(f"/api/v3/advanced-ai/coach/history/{bob_id}").json()["history"]) >= 1

        assert _analytics_history(alice, alice_id) == []
        assert _analytics_history(bob, bob_id) == bob_history
        assert alice.get(f"/api/v3/analytics/goals/{alice_id}").json()["goals"] == []
        assert len(bob.get(f"/api/v3/analytics/goals/{bob_id}").json()["goals"]) == 1

        assert (
            alice.get(f"/api/v3/xr/eye-tracking/{ids[alice_id]['xr_sid']}/analysis").status_code
            == 404
        )
        assert (
            bob.get(f"/api/v3/xr/eye-tracking/{ids[bob_id]['xr_sid']}/analysis").status_code == 200
        )
        assert (
            bob.post(f"/api/v3/xr/social/room/{ids[alice_id]['xr_room']}/join").status_code == 404
        )
        assert bob.post(f"/api/v3/xr/social/room/{ids[bob_id]['xr_room']}/join").json()[
            "participants"
        ] == [bob_id]
        assert bob.post(f"/api/v3/xr/social/room/{bob_solo_xr_room}/join").json()[
            "participants"
        ] == [bob_id]
        assert ids[alice_id]["xr_sid"] not in xrcompat._sessions
        assert ids[bob_id]["xr_sid"] in xrcompat._sessions
        assert ids[alice_id]["xr_sid"] not in xrcompat._eye_records
        assert ids[bob_id]["xr_sid"] in xrcompat._eye_records
        assert ids[alice_id]["xr_room"] not in xrcompat._rooms
        assert ids[bob_id]["xr_room"] in xrcompat._rooms
        assert bob_solo_xr_room in xrcompat._rooms
        assert xrcompat._rooms[ids[bob_id]["xr_room"]]["participants"] == [bob_id]
        assert xrcompat._rooms[bob_solo_xr_room]["participants"] == [bob_id]

        # Direct xrcompat.erase_user_data without prior forget_eye_tracking also purges
        # both _sessions and _eye_records while keeping Bob's session and fixations.
        assert (
            alice.post(
                "/api/v1/privacy/consent",
                json={"purpose": "PUR-BIOMETRIC", "granted": True},
            ).status_code
            == 200
        )
        direct_xr_sid = alice.post(
            "/api/v3/xr/session/start",
            json={"environment": "forest_glade", "duration_minutes": 20},
        ).json()["session_id"]
        assert (
            alice.post(
                "/api/v3/xr/eye-tracking/record",
                json={"session_id": direct_xr_sid, "fixations": [{"duration_ms": 180.0}]},
            ).status_code
            == 200
        )
        assert direct_xr_sid in xrcompat._sessions
        assert direct_xr_sid in xrcompat._eye_records
        assert xrcompat.erase_user_data(alice_id) == 2
        assert direct_xr_sid not in xrcompat._sessions
        assert direct_xr_sid not in xrcompat._eye_records
        assert ids[bob_id]["xr_sid"] in xrcompat._sessions
        assert ids[bob_id]["xr_sid"] in xrcompat._eye_records
    finally:
        for mod in (
            multiprotocolentrainmentcompat,
            vibranaentrainmentcompat,
            aicompat,
            aicontentcompat,
            aigencompat,
            adv_state,
            ana_state,
            xrcompat,
        ):
            mod.erase_user_data(alice_id)
            mod.erase_user_data(bob_id)
        reset_rights_store()


def test_every_remaining_compat_store_erases_alice_and_preserves_bob(
    grant_biometrics: Callable[[str], None],
) -> None:
    """Exercise all remaining 28 registered stores end-to-end (Alice erased, Bob intact).

    Covers 23 router-backed stores with full public HTTP seed and public HTTP
    read-back (including ``eeg``, ``gamma``, ``sync``, ``coachcompat``, and
    ``wellnessaicompat``), ``mobilecompat`` (HTTP-write-only router: seeded via
    ``POST /api/v3/mobile/device/{device_id}/push-token`` and checked via
    idempotent erasure counts), and the 4 non-router service modules
    (``research_export_compat``, ``adaptive_compat``, ``clinical_protocols_compat``,
    and ``voiceai.compat``) via their public Python service APIs.
    """
    from fluctara.api.v1 import (
        cgmcompat,
        clinicalcertcompat,
        clinicalcompat,
        datacompat,
        eeg,
        eeg_compat,
        gamma,
        gamma_compat,
        genuscompat,
        i18ncompat,
        mobilecompat,
        naturallanguagecompat,
        notificationscompat,
        protocolscompat,
        reportingcompat,
        researchcompat,
        researchcorecompat,
        scpncompat,
        sdkcompat,
        spatialcompat,
        ssgfcompat,
        sync,
        tenantcompat,
        webxrcompat,
    )
    from fluctara.api.v1.coachcompat import state as coach_state
    from fluctara.api.v1.coachcompat import v2_routes as coach_v2_routes
    from fluctara.api.v1.wellnessaicompat import routes as wellness_routes
    from fluctara.api.v1.wellnessaicompat import state as wellness_state
    from fluctara.clinicalvalidation import research_export_compat
    from fluctara.intelligence import adaptive_compat
    from fluctara.protocols import clinical_protocols_compat
    from fluctara.voiceai import compat as voiceai_compat

    alice_id, bob_id = "alice-rem", "bob-rem"
    grant_biometrics(alice_id)
    grant_biometrics(bob_id)

    app = _make_app(
        cgmcompat.router,
        clinicalcertcompat.router,
        clinicalcompat.router,
        datacompat.router,
        eeg.router,
        gamma.router,
        genuscompat.router,
        i18ncompat.router,
        mobilecompat.router,
        naturallanguagecompat.router,
        notificationscompat.router,
        protocolscompat.router,
        reportingcompat.router,
        researchcompat.router,
        researchcorecompat.router,
        scpncompat.router,
        sdkcompat.router,
        spatialcompat.router,
        ssgfcompat.router,
        sync.router,
        tenantcompat.router,
        webxrcompat.router,
        coach_v2_routes.router_v2,
        wellness_routes.router,
    )
    alice, bob = _client(app, alice_id), _client(app, bob_id)

    cleanups: list[Callable[[str], int]] = [
        cgmcompat.erase_user_data,
        clinicalcertcompat.erase_user_data,
        clinicalcompat.erase_user_data,
        datacompat.erase_user_data,
        eeg_compat.erase_user_data,
        gamma_compat.erase_user_data,
        genuscompat.erase_user_data,
        i18ncompat.erase_user_data,
        mobilecompat.erase_user_data,
        naturallanguagecompat.erase_user_data,
        notificationscompat.erase_user_data,
        protocolscompat.erase_user_data,
        reportingcompat.erase_user_data,
        researchcompat.erase_user_data,
        researchcorecompat.erase_user_data,
        scpncompat.erase_user_data,
        sdkcompat.erase_user_data,
        spatialcompat.erase_user_data,
        ssgfcompat.erase_user_data,
        sync.erase_user_data,
        tenantcompat.erase_user_data,
        webxrcompat.erase_user_data,
        coach_state.erase_user_data,
        wellness_state.erase_user_data,
        research_export_compat.erase_user_data,
        adaptive_compat.erase_user_data,
        clinical_protocols_compat.erase_user_data,
        voiceai_compat.erase_user_data,
    ]
    ids: dict[str, dict[str, str]] = {alice_id: {}, bob_id: {}}
    try:
        # 1. Public HTTP route seeding for all 24 router-backed stores
        for c, uid in ((alice, alice_id), (bob, bob_id)):
            assert c.post("/api/v2/cgm/connect/simulated").status_code == 200

            trial_resp = c.post(
                "/api/v3/clinical-cert/trials",
                json={
                    "template": "efficacy_study",
                    "sponsor": f"Sp-{uid}",
                    "principal_investigator": "PI",
                    "sites": [{"name": "Site 1"}],
                },
            )
            assert trial_resp.status_code == 200
            ids[uid]["trial_id"] = trial_resp.json()["trial_id"]
            sub_resp = c.post(
                "/api/v3/clinical-cert/regulatory/submission",
                json={"region": "fda", "device_class": "class_ii", "submission_type": "510k"},
            )
            assert sub_resp.status_code == 200
            ids[uid]["sub_id"] = sub_resp.json()["submission_id"]

            st_resp = c.post(
                "/api/v3/clinical/studies/create",
                json={
                    "name": f"S-{uid}",
                    "description": "Clinical study description",
                    "study_type": "rct",
                    "arms": [{"name": "control"}, {"name": "active"}],
                    "primary_outcome": "PHQ9",
                    "target_enrollment": 10,
                },
            )
            assert st_resp.status_code == 200, st_resp.text
            st_id = st_resp.json()["study"]["study_id"]
            ids[uid]["clinical_study_id"] = st_id
            assert (
                c.post("/api/v3/clinical/compliance/register", json={"study_id": st_id}).status_code
                == 200
            )
            cl_part = c.post(
                "/api/v3/clinical/participants/enroll",
                json={
                    "study_id": st_id,
                    "demographics": {"age": 35},
                    "baseline_assessments": {"PHQ9": 12.0},
                },
            )
            assert cl_part.status_code == 200
            ids[uid]["clinical_pid"] = cl_part.json()["enrollment"]["participant_id"]
            assert (
                c.post(
                    "/api/v3/clinical/adverse-events/report",
                    json={
                        "participant_id": ids[uid]["clinical_pid"],
                        "description": "headache",
                        "severity": "mild",
                        "seriousness": "non-serious",
                        "relatedness": "possible",
                        "reporter": "PI",
                    },
                ).status_code
                == 200
            )

            assert (
                c.post(
                    "/api/v3/data/consent", json={"consent_type": "research", "granted": True}
                ).status_code
                == 200
            )

            assert (
                c.post("/api/v2/eeg/connect", json={"device_type": "simulated"}).status_code == 200
            )
            assert (
                c.post("/api/v2/eeg/session/start", json={"target_frequency": 10.0}).status_code
                == 200
            )

            assert (
                c.post(
                    "/api/v2/gamma/session/start", json={"preset_id": "genus_audio_only"}
                ).status_code
                == 200
            )

            assert c.post("/api/v5/genus/enroll", json={"age": 42}).status_code == 200

            assert (
                c.post(
                    "/api/v3/i18n/preferences", json={"language": "en", "timezone": "UTC"}
                ).status_code
                == 200
            )
            a11y_resp = c.post("/api/v3/i18n/accessibility/profiles", json={"name": f"A11y-{uid}"})
            assert a11y_resp.status_code == 200
            ids[uid]["a11y_profile_id"] = a11y_resp.json()["id"]

            assert (
                c.post(
                    "/api/v3/mobile/device/d1/push-token", json={"push_token": f"tok-{uid}"}
                ).status_code
                == 200
            )

            assert (
                c.post(
                    "/api/v2/natural-language/process",
                    json={"text": "help me relax", "session_id": "nl1"},
                ).status_code
                == 200
            )

            assert (
                c.post(
                    "/api/v3/notifications/preferences", json={"digest_frequency": "daily"}
                ).status_code
                == 200
            )
            assert (
                c.post(
                    "/api/v3/notifications/rules",
                    json={
                        "name": f"R-{uid}",
                        "conditions": [{"metric": "x", "operator": "gt", "threshold": 1.0}],
                        "template_id": "t1",
                    },
                ).status_code
                == 200
            )

            proto_resp = c.post("/api/v2/protocols/session/start/alpha_relax")
            assert proto_resp.status_code == 200
            ids[uid]["proto_sid"] = proto_resp.json()["session_id"]

            assert (
                c.post(
                    "/api/v3/reporting/reports",
                    json={"title": f"Rep-{uid}", "report_type": "usage_summary"},
                ).status_code
                == 200
            )

            rs_resp = c.post(
                "/api/v3/research/studies",
                json={
                    "title": f"RS-{uid}",
                    "principal_investigator": "PI",
                    "lead_institution": "Inst",
                    "protocol_type": "rct_parallel",
                },
            )
            assert rs_resp.status_code == 200
            rs_id = rs_resp.json()["study_id"]
            ids[uid]["rs_study_id"] = rs_id
            rp_resp = c.post(
                f"/api/v3/research/studies/{rs_id}/participants",
                json={"demographics": {"age": 29}},
            )
            assert rp_resp.status_code == 200
            rp_id = rp_resp.json()["participant_id"]
            ids[uid]["rs_pid"] = rp_id
            assert (
                c.post(
                    f"/api/v3/research/participants/{rp_id}/data",
                    json={"session_id": "rs-s1", "data_type": "hrv", "values": {"rmssd": 48.0}},
                ).status_code
                == 200
            )
            rpub_resp = c.post(
                f"/api/v3/research/studies/{rs_id}/publications",
                json={"title": f"Pub-{uid}", "authors": ["PI"]},
            )
            assert rpub_resp.status_code == 200
            ids[uid]["rs_pub_id"] = rpub_resp.json()["publication_id"]
            assert (
                c.post(
                    f"/api/v3/research/studies/{rs_id}/irb",
                    json={"institution": "Inst", "irb_number": "IRB-1"},
                ).status_code
                == 200
            )
            rres_resp = c.post(
                "/api/v3/research/researchers",
                json={
                    "name": f"Dr-{uid}",
                    "email": f"{uid}@example.org",
                    "institution": "Inst",
                    "specializations": ["eeg"],
                },
            )
            assert rres_resp.status_code == 200
            ids[uid]["rs_rid"] = rres_resp.json()["researcher_id"]
            rinst_resp = c.post(
                "/api/v3/research/institutions",
                json={"name": f"Inst-{uid}", "country": "CH"},
            )
            assert rinst_resp.status_code == 200
            ids[uid]["rs_iid"] = rinst_resp.json()["institution_id"]

            rc_resp = c.post(
                "/api/v3/research-core/study/create",
                json={"title": f"RC-{uid}", "pi_name": "PI", "institution": "Inst"},
            )
            assert rc_resp.status_code == 200
            ids[uid]["rc_study_id"] = rc_resp.json()["study_id"]

            assert c.post("/api/v3/scpn/init", json={}).status_code == 200
            assert c.post("/api/v3/scpn/step", json={"n_steps": 5}).status_code == 200

            org_resp = c.post(
                "/api/v3/sdk/organizations",
                json={
                    "name": f"Org-{uid}",
                    "type": "clinic",
                    "contact_email": f"{uid}@example.com",
                },
            )
            assert org_resp.status_code == 200
            ids[uid]["org_id"] = org_resp.json()["organization_id"]

            scene_resp = c.post("/api/v3/spatial/scene/create", json={"scene_type": "immersive"})
            assert scene_resp.status_code == 200
            ids[uid]["scene_id"] = scene_resp.json()["scene_id"]

            assert c.post("/api/v3/ssgf/init", json={"N": 8}).status_code == 200
            assert c.post("/api/v3/ssgf/step", json={"n_steps": 5}).status_code == 200

            assert (
                c.post(
                    "/api/v1/sync/backup",
                    json={"session_id": f"sync-{uid}", "data": {"k": 1}},
                ).status_code
                == 200
            )
            sync_share = c.post(
                "/api/v1/sync/share",
                json={"name": f"Sync-{uid}", "privacy": "public", "tags": ["compat-erase"]},
            )
            assert sync_share.status_code == 200
            ids[uid]["sync_pid"] = sync_share.json()["protocol_id"]

            assert (
                c.post(
                    "/api/v3/tenant/tenants",
                    json={
                        "name": f"Ten-{uid}",
                        "contact_email": f"{uid}@example.com",
                        "tier": "professional",
                    },
                ).status_code
                == 200
            )

            wxr_resp = c.post("/api/v3/webxr/session/create", json={"environment": "calm_room"})
            assert wxr_resp.status_code == 200
            ids[uid]["wxr_sid"] = wxr_resp.json()["session_id"]

            assert (
                c.post(
                    "/api/v2/coach/session/record",
                    json={
                        "user_id": uid,
                        "goal": "focus",
                        "protocol": "alpha",
                        "duration_minutes": 15,
                        "frequency_hz": 10.0,
                    },
                ).status_code
                == 200
            )

            assert (
                c.post(
                    "/api/v3/wellness-ai/data/record",
                    json={"user_id": uid, "metric": "mood", "value": 7.0},
                ).status_code
                == 200
            )

        # Bob hosts a WebXR room and Alice joins it (verifies membership cleanup)
        bob_wxr_room = bob.post("/api/v3/webxr/room/create", json={"name": "BobWXR"}).json()[
            "room_id"
        ]
        assert (
            alice.post("/api/v3/webxr/room/join", json={"room_id": bob_wxr_room}).status_code == 200
        )

        # 2. Public Python service API seeding for the 4 non-router service modules
        for uid in (alice_id, bob_id):
            research_export_compat.get_research_export_compat_service(uid).record_consent(
                participant_id=uid,
                study_id="st1",
                consent_version="1.0",
                consent_types=["research"],
            )
            adaptive_compat.get_adaptive_service().get_or_create_profile(uid)
            clinical_protocols_compat.get_clinical_protocols_compat_service().record_genus_session(
                user_id=uid,
                session_id=f"gs-{uid}",
                duration_minutes=30.0,
                completed=True,
                modality="visual",
                date_value="2026-11-24",
            )
            voiceai_compat.get_ai_voice_compat_service().create_twin(
                {"user_id": "twin1", "goal": "focus"}, owner=uid
            )

        # Erase Alice via the rights adapter
        erased_count = _erase_alice(alice_id)
        assert erased_count == 48

        # Every single store reports 0 on second erase for Alice (run BEFORE lazy-creating GETs)
        for fn in cleanups:
            assert fn(alice_id) == 0

        # Erasing bare studies (no enrolled participants, publications, or IRBs) preserves Bob.
        bare_c_resp = alice.post(
            "/api/v3/clinical/studies/create",
            json={"name": "Bare-C", "description": "Empty clinical study"},
        )
        assert bare_c_resp.status_code == 200
        bare_c_id = bare_c_resp.json()["study"]["study_id"]
        bare_r_resp = alice.post(
            "/api/v3/research/studies",
            json={
                "title": "Bare-R",
                "principal_investigator": "PI",
                "lead_institution": "Inst",
                "protocol_type": "rct_parallel",
            },
        )
        assert bare_r_resp.status_code == 200
        bare_r_id = bare_r_resp.json()["study_id"]
        assert _erase_alice(alice_id) == 2

        # 3. Public HTTP read-backs across all 23 GET-capable HTTP routers
        #    (Alice cleared/reset, Bob intact)
        assert alice.get("/api/v2/cgm/status").json()["connected"] is False
        assert bob.get("/api/v2/cgm/status").json()["connected"] is True

        assert (
            alice.get(
                f"/api/v3/clinical-cert/trials/{ids[alice_id]['trial_id']}/metrics"
            ).status_code
            == 404
        )
        assert (
            bob.get(f"/api/v3/clinical-cert/trials/{ids[bob_id]['trial_id']}/metrics").status_code
            == 200
        )
        assert alice.get("/api/v3/clinical-cert/status").json()["total_submissions"] == 0
        assert bob.get("/api/v3/clinical-cert/status").json()["total_submissions"] == 1
        assert ids[alice_id]["trial_id"] not in clinicalcertcompat._trials
        assert ids[alice_id]["trial_id"] not in clinicalcertcompat._trial_owners
        assert ids[bob_id]["trial_id"] in clinicalcertcompat._trials
        assert clinicalcertcompat._trial_owners.get(ids[bob_id]["trial_id"]) == bob_id
        assert ids[alice_id]["sub_id"] not in clinicalcertcompat._submissions
        assert ids[alice_id]["sub_id"] not in clinicalcertcompat._submission_owners
        assert ids[bob_id]["sub_id"] in clinicalcertcompat._submissions
        assert clinicalcertcompat._submission_owners.get(ids[bob_id]["sub_id"]) == bob_id

        assert alice.get("/api/v3/clinical/studies").json()["count"] == 0
        assert bob.get("/api/v3/clinical/studies").json()["count"] == 1
        assert (
            alice.get(
                f"/api/v3/clinical/compliance/{ids[alice_id]['clinical_study_id']}/report"
            ).status_code
            == 404
        )
        assert (
            bob.get(
                f"/api/v3/clinical/compliance/{ids[bob_id]['clinical_study_id']}/report"
            ).status_code
            == 200
        )
        assert (
            alice.get(f"/api/v3/clinical/participants/{ids[alice_id]['clinical_pid']}").status_code
            == 404
        )
        assert (
            bob.get(f"/api/v3/clinical/participants/{ids[bob_id]['clinical_pid']}").status_code
            == 200
        )
        assert (
            alice.get("/api/v3/clinical/dashboard/overview").json()["summary"]["adverse_events"]
            == 0
        )
        assert (
            bob.get("/api/v3/clinical/dashboard/overview").json()["summary"]["adverse_events"] == 1
        )
        assert ids[alice_id]["clinical_study_id"] not in clinicalcompat._studies
        assert ids[alice_id]["clinical_study_id"] not in clinicalcompat._study_owners
        assert bare_c_id not in clinicalcompat._studies
        assert bare_c_id not in clinicalcompat._study_owners
        assert ids[bob_id]["clinical_study_id"] in clinicalcompat._studies
        assert clinicalcompat._study_owners.get(ids[bob_id]["clinical_study_id"]) == bob_id
        assert ids[alice_id]["clinical_pid"] not in clinicalcompat._participants
        assert ids[bob_id]["clinical_pid"] in clinicalcompat._participants
        assert all(
            ae.get("study_id") != ids[alice_id]["clinical_study_id"]
            for ae in clinicalcompat._adverse_events
        )
        assert any(
            ae.get("study_id") == ids[bob_id]["clinical_study_id"]
            for ae in clinicalcompat._adverse_events
        )
        assert (
            alice_id,
            ids[alice_id]["clinical_study_id"],
        ) not in clinicalcompat._compliance_records
        assert (
            bob_id,
            ids[bob_id]["clinical_study_id"],
        ) in clinicalcompat._compliance_records
        assert all(entry.get("user_id") != alice_id for entry in clinicalcompat._audit_trail)
        assert any(entry.get("user_id") == bob_id for entry in clinicalcompat._audit_trail)

        assert (
            alice.get(
                f"/api/v3/data/consent/{alice_id}", params={"consent_type": "research"}
            ).json()["granted"]
            is False
        )
        assert (
            bob.get(f"/api/v3/data/consent/{bob_id}", params={"consent_type": "research"}).json()[
                "granted"
            ]
            is True
        )

        assert alice.get("/api/v2/eeg/session/summary").json()["active_session"] is False
        assert bob.get("/api/v2/eeg/session/summary").json()["active_session"] is True

        assert alice.get("/api/v2/gamma/session/state").json()["active_session"] is False
        assert bob.get("/api/v2/gamma/session/state").json()["active_session"] is True

        assert alice.get(f"/api/v5/genus/progress/{alice_id}").status_code == 404
        assert bob.get(f"/api/v5/genus/progress/{bob_id}").status_code == 200

        assert alice.get(f"/api/v3/i18n/preferences/{alice_id}").status_code == 404
        assert bob.get(f"/api/v3/i18n/preferences/{bob_id}").status_code == 200
        assert (
            alice.get(
                f"/api/v3/i18n/accessibility/profiles/{ids[alice_id]['a11y_profile_id']}"
            ).status_code
            == 404
        )
        assert (
            bob.get(
                f"/api/v3/i18n/accessibility/profiles/{ids[bob_id]['a11y_profile_id']}"
            ).status_code
            == 200
        )

        # mobilecompat has no GET route; verified via idempotency above and Bob's count below
        assert alice.get("/api/v2/natural-language/conversation/nl1").json()["message_count"] == 0
        assert bob.get("/api/v2/natural-language/conversation/nl1").json()["message_count"] >= 1

        assert (
            alice.get(f"/api/v3/notifications/preferences/{alice_id}").json()["digest_frequency"]
            == "realtime"
        )
        assert (
            bob.get(f"/api/v3/notifications/preferences/{bob_id}").json()["digest_frequency"]
            == "daily"
        )
        assert alice.get("/api/v3/notifications/rules").json()["rules"] == []
        assert len(bob.get("/api/v3/notifications/rules").json()["rules"]) == 1

        assert (
            alice.get(f"/api/v2/protocols/session/{ids[alice_id]['proto_sid']}").status_code == 404
        )
        assert bob.get(f"/api/v2/protocols/session/{ids[bob_id]['proto_sid']}").status_code == 200

        assert alice.get("/api/v3/reporting/reports").json()["count"] == 0
        assert bob.get("/api/v3/reporting/reports").json()["count"] == 1

        assert alice.get("/api/v3/research/studies").json()["count"] == 0
        assert bob.get("/api/v3/research/studies").json()["count"] == 1
        alice_rs_status = alice.get("/api/v3/research/status").json()
        bob_rs_status = bob.get("/api/v3/research/status").json()
        for key in (
            "total_studies",
            "total_researchers",
            "total_institutions",
            "total_participants",
            "total_publications",
        ):
            assert alice_rs_status[key] == 0
            assert bob_rs_status[key] == 1
        assert (
            alice.get(f"/api/v3/research/researchers/{ids[alice_id]['rs_rid']}").status_code == 404
        )
        assert (
            alice.patch(
                f"/api/v3/research/publications/{ids[alice_id]['rs_pub_id']}",
                json={"status": "published"},
            ).status_code
            == 404
        )
        assert (
            bob.get(f"/api/v3/research/participants/{ids[bob_id]['rs_pid']}/data").json()["count"]
            == 1
        )
        assert (
            bob.patch(
                f"/api/v3/research/studies/{ids[bob_id]['rs_study_id']}/irb",
                json={"irb_number": "IRB-1", "status": "approved"},
            ).status_code
            == 200
        )
        assert ids[alice_id]["rs_study_id"] not in researchcompat._studies
        assert ids[alice_id]["rs_study_id"] not in researchcompat._study_owner
        assert bare_r_id not in researchcompat._studies
        assert bare_r_id not in researchcompat._study_owner
        assert ids[bob_id]["rs_study_id"] in researchcompat._studies
        assert researchcompat._study_owner.get(ids[bob_id]["rs_study_id"]) == bob_id
        assert ids[alice_id]["rs_pid"] not in researchcompat._participants
        assert ids[bob_id]["rs_pid"] in researchcompat._participants
        assert ids[alice_id]["rs_pid"] not in researchcompat._data_points
        assert ids[bob_id]["rs_pid"] in researchcompat._data_points
        assert ids[alice_id]["rs_pub_id"] not in researchcompat._publications
        assert ids[bob_id]["rs_pub_id"] in researchcompat._publications
        assert f"{ids[alice_id]['rs_study_id']}:IRB-1" not in researchcompat._irbs
        assert f"{ids[bob_id]['rs_study_id']}:IRB-1" in researchcompat._irbs
        assert ids[alice_id]["rs_rid"] not in researchcompat._researchers
        assert ids[alice_id]["rs_rid"] not in researchcompat._researcher_owner
        assert ids[bob_id]["rs_rid"] in researchcompat._researchers
        assert researchcompat._researcher_owner.get(ids[bob_id]["rs_rid"]) == bob_id
        assert ids[alice_id]["rs_iid"] not in researchcompat._institutions
        assert ids[alice_id]["rs_iid"] not in researchcompat._institution_owner
        assert ids[bob_id]["rs_iid"] in researchcompat._institutions
        assert researchcompat._institution_owner.get(ids[bob_id]["rs_iid"]) == bob_id

        assert (
            alice.get(f"/api/v3/research-core/study/{ids[alice_id]['rc_study_id']}").status_code
            == 404
        )
        assert (
            bob.get(f"/api/v3/research-core/study/{ids[bob_id]['rc_study_id']}").status_code == 200
        )

        assert alice.get("/api/v3/scpn/state").json()["time"] == 0.0
        assert bob.get("/api/v3/scpn/state").json()["time"] > 0.0

        assert alice.get(f"/api/v3/sdk/organizations/{ids[alice_id]['org_id']}").status_code == 404
        assert bob.get(f"/api/v3/sdk/organizations/{ids[bob_id]['org_id']}").status_code == 200

        assert alice.get(f"/api/v3/spatial/scene/{ids[alice_id]['scene_id']}").status_code == 404
        assert bob.get(f"/api/v3/spatial/scene/{ids[bob_id]['scene_id']}").status_code == 200
        assert ids[alice_id]["scene_id"] not in spatialcompat._SCENES
        assert ids[alice_id]["scene_id"] not in spatialcompat._scene_owner
        assert ids[bob_id]["scene_id"] in spatialcompat._SCENES
        assert spatialcompat._scene_owner.get(ids[bob_id]["scene_id"]) == bob_id

        assert alice.get("/api/v3/ssgf/state").json()["step"] == 0
        assert bob.get("/api/v3/ssgf/state").json()["step"] == 5

        assert alice.get("/api/v1/sync/backups").json()["backups"] == []
        assert len(bob.get("/api/v1/sync/backups").json()["backups"]) == 1
        assert alice.get(f"/api/v1/sync/download/{ids[alice_id]['sync_pid']}").status_code == 404
        assert bob.get(f"/api/v1/sync/download/{ids[bob_id]['sync_pid']}").status_code == 200

        assert alice.get("/api/v3/tenant/tenants").json()["count"] == 0
        assert bob.get("/api/v3/tenant/tenants").json()["count"] == 1

        assert alice.get(f"/api/v3/webxr/session/{ids[alice_id]['wxr_sid']}").status_code == 404
        assert bob.get(f"/api/v3/webxr/session/{ids[bob_id]['wxr_sid']}").status_code == 200
        assert bob.get(f"/api/v3/webxr/room/{bob_wxr_room}").json()["participants"] == [bob_id]

        assert alice.get(f"/api/v2/coach/stats/{alice_id}").json()["total_sessions"] == 0
        assert bob.get(f"/api/v2/coach/stats/{bob_id}").json()["total_sessions"] == 1

        assert alice.get(f"/api/v3/wellness-ai/data/{alice_id}/history").json()["count"] == 0
        assert bob.get(f"/api/v3/wellness-ai/data/{bob_id}/history").json()["count"] == 1

        # 4. Public service API read-backs for the 4 non-router service modules
        assert (
            research_export_compat.get_research_export_compat_service(alice_id).get_audit_log()
            == []
        )
        assert (
            len(research_export_compat.get_research_export_compat_service(bob_id).get_audit_log())
            == 1
        )
        assert not adaptive_compat.get_adaptive_service().has_user(alice_id)
        assert adaptive_compat.get_adaptive_service().has_user(bob_id)
        assert (
            clinical_protocols_compat.get_clinical_protocols_compat_service().get_consistency(
                alice_id
            )["metrics"]["total_sessions"]
            == 0
        )
        assert (
            clinical_protocols_compat.get_clinical_protocols_compat_service().get_consistency(
                bob_id
            )["metrics"]["total_sessions"]
            == 1
        )
        alice_voice = voiceai_compat.get_ai_voice_compat_service().recommend(
            "twin1", {}, owner=alice_id
        )
        bob_voice = voiceai_compat.get_ai_voice_compat_service().recommend(
            "twin1", {}, owner=bob_id
        )
        assert "requested focus state" not in alice_voice["reasoning"]
        assert "requested focus state" in bob_voice["reasoning"]

        # mobilecompat has no GET route: Bob's single token is still present when erased on cleanup
        assert mobilecompat.erase_user_data(bob_id) == 1
    finally:
        for fn in cleanups:
            fn(alice_id)
            fn(bob_id)
