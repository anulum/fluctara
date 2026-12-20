# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group consent ordering
"""Exercise authenticated room mutations across a concurrent biometric withdrawal."""

from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.models import Base
from fluctara.platform.auth import create_token, get_auth_secret


@pytest.mark.parametrize("action", ["evs_update", "share", "rest_share"])
@pytest.mark.parametrize("renew", [False, True])
def test_withdrawal_overtakes_admitted_action(
    client: TestClient,
    grant_biometrics: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    renew: bool,
) -> None:
    """The original request cannot use a later grant or restore a cleared score."""
    from fluctara.sessions.group import GroupRoomManager

    subject = f"order-{action}-{renew}"
    token = create_token(subject, get_auth_secret())
    client.headers["Authorization"] = f"Bearer {token}"
    grant_biometrics(subject)
    method = "post_evs" if action == "evs_update" else "set_share"
    original = getattr(GroupRoomManager, method)

    # Real requests cannot schedule a withdrawal precisely between admission
    # and mutation. Delay only the call and run the actual store method once.
    def after_withdrawal(*args: Any, **kwargs: Any) -> Any:
        """Commit a real withdrawal before resuming the admitted call."""
        response = client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert response.json() == {"withdrawn": True}
        if renew:
            grant_biometrics(subject)
        return original(*args, **kwargs)

    with client.websocket_connect(f"/ws/group?token={token}") as ws:
        ws.send_json({"action": "create", "display_name": "Owner"})
        room_id = ws.receive_json()["room_id"]
        path = f"/api/v1/sessions/group/rooms/{room_id}"
        with monkeypatch.context() as schedule:
            schedule.setattr(GroupRoomManager, method, after_withdrawal)
            if action == "rest_share":
                reply = client.post(f"{path}/share", json={"share": "room"})
                result = reply.json().get("detail", {})
            else:
                ws.send_json({"action": action, "share": "room", "evs_score": 82})
                result = ws.receive_json()
        seat = client.get(path).json()["participants"][0]
        assert (seat["share"], seat["evs_score"]) == ("none", None)
        assert result["code"] == "privacy_choice_required"
        assert result["purpose"] == "PUR-BIOMETRIC"
        assert result["reason"] == ("choice_changed" if renew else "withdrawn")
        if action == "rest_share":
            assert reply.status_code == 403
        ws.send_json({"action": "share", "share": "none"})
        assert ws.receive_json() == {"type": "share_set", "share": "none"}


def _withdraw_in_worker(database: str, subject: str) -> int:
    """Use independent rights and room connections, without sharing the writer's stripe."""
    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.privacy.registry import notice_version_for
    from fluctara.sessions.group import forget_group_evs

    get_rights_store().record_grant(
        subject,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=False,
        decision_code="user.withdrawal",
    )
    engine = create_engine(database)
    try:
        with Session(engine) as db:
            return forget_group_evs(subject, db)
    finally:
        engine.dispose()


def test_first_score_cannot_commit_over_a_concurrent_empty_seat_cleanup(
    grant_biometrics: Callable[[str], None], tmp_path: Path
) -> None:
    """A withdrawal after the last check invalidates the pending room version."""
    from fluctara.api.v1.group_choice import RoomChoiceRequired, bind_room_choice
    from fluctara.sessions.group import GroupRoomManager

    subject = "first-score"
    grant_biometrics(subject)
    database = f"sqlite:///{tmp_path / 'rooms.db'}"
    engine = create_engine(database)
    Base.metadata.create_all(engine)
    try:
        with (
            Session(engine) as db,
            ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as worker,
        ):
            manager = GroupRoomManager(db)
            room_id = manager.create_room(subject, host_display_name="Owner").room_id
            verify = bind_room_choice(subject)
            attempts = 0

            def interleave() -> None:
                """Finish a real cross-process cleanup between verification and commit."""
                nonlocal attempts
                attempts += 1
                verify()
                assert attempts == 1
                assert worker.submit(_withdraw_in_worker, database, subject).result(timeout=90) == 0

            with pytest.raises(RoomChoiceRequired) as refusal:
                manager.post_evs(room_id, subject, 82.0, verify_choice=interleave)
            assert refusal.value.reason == "withdrawn"
            assert attempts == 2
            room = manager.get_room(room_id)
            assert room is not None and room.participants[0].evs_score is None
    finally:
        engine.dispose()
