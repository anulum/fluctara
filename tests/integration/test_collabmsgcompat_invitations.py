# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Collab-msg compatibility invitation tests
"""Private channel membership by invitation on ``/api/v3/collab-msg`` (owner decision 2026-11-23).

The compatibility surface let anyone join a private channel by id and put the people named at
creation straight into it. Now those people are invited by the creator and join themselves, a
member invites, the inviter or the creator revokes, the creator removes, and a direct channel
holds the creator and exactly one other person. The module keeps its state in process memory,
so every test uses its own user ids instead of clearing that state.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v3/collab-msg"


@pytest.fixture(scope="module")
def app() -> TestClient:
    """A client for the application; each test uses its own user ids."""
    return TestClient(create_app())


@pytest.fixture
def ids() -> dict[str, str]:
    """Fresh user ids for one test, so the in-memory state of other tests never interferes."""
    tag = uuid.uuid4().hex[:8]
    return {role: f"{role}-{tag}" for role in ("owner", "guest", "other", "mallory")}


def _as(app: TestClient, user_id: str) -> TestClient:
    client = TestClient(app.app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _create(client: TestClient, channel_type: str, members: list[str] | None = None) -> Any:
    body: dict[str, Any] = {"name": "team", "channel_type": channel_type}
    if members is not None:
        body["members"] = members
    return client.post(f"{_BASE}/channels", json=body)


def _private(app: TestClient, ids: dict[str, str], members: list[str] | None = None) -> str:
    r = _create(_as(app, ids["owner"]), "private", members)
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


def test_people_named_at_creation_are_invited_not_added(
    app: TestClient, ids: dict[str, str]
) -> None:
    """People named at creation are invited not added."""
    owner, guest = _as(app, ids["owner"]), _as(app, ids["guest"])
    created = _create(owner, "private", [ids["guest"], ids["owner"]]).json()

    assert created["members"] == [ids["owner"]]
    assert created["invited"] == {ids["guest"]: ids["owner"]}
    assert guest.get(f"{_BASE}/invitations").json() == {
        "invitations": [
            {
                "channel_id": created["id"],
                "name": "team",
                "channel_type": "private",
                "invited_by": ids["owner"],
            }
        ],
        "count": 1,
    }
    assert guest.post(f"{_BASE}/channels/{created['id']}/join").status_code == 200
    assert guest.get(f"{_BASE}/invitations").json() == {"invitations": [], "count": 0}
    assert guest.get(f"{_BASE}/channels/{created['id']}").json()["members"] == [
        ids["owner"],
        ids["guest"],
    ]


def test_an_uninvited_user_cannot_join_a_private_channel(
    app: TestClient, ids: dict[str, str]
) -> None:
    """An uninvited user cannot join a private channel."""
    cid = _private(app, ids)

    assert _as(app, ids["mallory"]).post(f"{_BASE}/channels/{cid}/join").status_code == 404


def test_a_member_invites_and_the_inviter_or_creator_revokes(
    app: TestClient, ids: dict[str, str]
) -> None:
    """A member invites and the inviter or creator revokes."""
    owner, guest, other = (_as(app, ids[r]) for r in ("owner", "guest", "other"))
    cid = _private(app, ids, [ids["guest"]])
    guest.post(f"{_BASE}/channels/{cid}/join")

    invited = guest.post(f"{_BASE}/channels/{cid}/invitations", json={"user_id": ids["other"]})
    assert invited.status_code == 200
    assert invited.json()["invited"] == {ids["other"]: ids["guest"]}
    assert (
        guest.post(
            f"{_BASE}/channels/{cid}/invitations", json={"user_id": ids["other"]}
        ).status_code
        == 400
    )
    assert (
        owner.post(
            f"{_BASE}/channels/{cid}/invitations", json={"user_id": ids["guest"]}
        ).status_code
        == 400
    )
    assert other.delete(f"{_BASE}/channels/{cid}/invitations/{ids['other']}").status_code == 404
    assert owner.delete(f"{_BASE}/channels/{cid}/invitations/{ids['other']}").status_code == 200
    assert other.post(f"{_BASE}/channels/{cid}/join").status_code == 404
    guest.post(f"{_BASE}/channels/{cid}/invitations", json={"user_id": ids["other"]})
    assert guest.delete(f"{_BASE}/channels/{cid}/invitations/{ids['other']}").status_code == 200
    assert guest.delete(f"{_BASE}/channels/{cid}/invitations/{ids['other']}").status_code == 404


def test_only_the_inviter_or_creator_may_revoke(app: TestClient, ids: dict[str, str]) -> None:
    """Only the inviter or creator may revoke."""
    guest, other = _as(app, ids["guest"]), _as(app, ids["other"])
    cid = _private(app, ids, [ids["guest"], ids["other"]])
    guest.post(f"{_BASE}/channels/{cid}/join")
    other.post(f"{_BASE}/channels/{cid}/join")
    other.post(f"{_BASE}/channels/{cid}/invitations", json={"user_id": ids["mallory"]})

    assert guest.delete(f"{_BASE}/channels/{cid}/invitations/{ids['mallory']}").status_code == 403


@pytest.mark.parametrize(("channel_type", "status"), [("public", 400), ("announcement", 400)])
def test_an_open_channel_takes_no_invitation(
    app: TestClient, ids: dict[str, str], channel_type: str, status: int
) -> None:
    """An open channel takes no invitation."""
    owner = _as(app, ids["owner"])
    cid = _create(owner, channel_type).json()["id"]

    assert (
        owner.post(
            f"{_BASE}/channels/{cid}/invitations", json={"user_id": ids["guest"]}
        ).status_code
        == status
    )
    assert (
        _as(app, ids["mallory"])
        .post(f"{_BASE}/channels/{cid}/invitations", json={"user_id": ids["guest"]})
        .status_code
        == 403
    )


def test_a_hidden_channel_is_404_for_an_invitation(app: TestClient, ids: dict[str, str]) -> None:
    """A hidden channel is 404 for an invitation."""
    cid = _private(app, ids)

    mallory = _as(app, ids["mallory"])
    assert (
        mallory.post(
            f"{_BASE}/channels/{cid}/invitations", json={"user_id": ids["other"]}
        ).status_code
        == 404
    )


def test_a_direct_channel_has_the_creator_and_exactly_one_other(
    app: TestClient, ids: dict[str, str]
) -> None:
    """A direct channel has the creator and exactly one other."""
    owner = _as(app, ids["owner"])

    assert _create(owner, "direct").status_code == 400
    assert _create(owner, "direct", [ids["guest"], ids["other"]]).status_code == 400
    created = _create(owner, "direct", [ids["guest"]])
    assert created.status_code == 200
    assert created.json()["members"] == [ids["owner"], ids["guest"]]
    cid = created.json()["id"]
    assert (
        owner.post(
            f"{_BASE}/channels/{cid}/invitations", json={"user_id": ids["other"]}
        ).status_code
        == 400
    )
    assert owner.delete(f"{_BASE}/channels/{cid}/members/{ids['guest']}").status_code == 400
    dm = owner.post(f"{_BASE}/dm", json={"user_b": ids["other"]})
    assert dm.json()["members"] == [ids["owner"], ids["other"]]


def test_the_creator_removes_a_member_who_then_needs_an_invitation(
    app: TestClient, ids: dict[str, str]
) -> None:
    """The creator removes a member who then needs an invitation."""
    owner, guest, other = (_as(app, ids[r]) for r in ("owner", "guest", "other"))
    cid = _private(app, ids, [ids["guest"], ids["other"]])
    guest.post(f"{_BASE}/channels/{cid}/join")
    other.post(f"{_BASE}/channels/{cid}/join")

    assert guest.delete(f"{_BASE}/channels/{cid}/members/{ids['other']}").status_code == 403
    assert owner.delete(f"{_BASE}/channels/{cid}/members/{ids['owner']}").status_code == 400
    assert owner.delete(f"{_BASE}/channels/{cid}/members/{ids['mallory']}").status_code == 404
    removed = owner.delete(f"{_BASE}/channels/{cid}/members/{ids['guest']}")
    assert removed.status_code == 200
    assert removed.json()["members"] == [ids["owner"], ids["other"]]
    assert guest.get(f"{_BASE}/channels/{cid}/messages").status_code == 404
    assert guest.post(f"{_BASE}/channels/{cid}/join").status_code == 404
    assert (
        _as(app, ids["mallory"])
        .delete(f"{_BASE}/channels/{cid}/members/{ids['other']}")
        .status_code
        == 404
    )


def test_a_public_channel_has_no_removal(app: TestClient, ids: dict[str, str]) -> None:
    """A public channel has no removal."""
    owner = _as(app, ids["owner"])
    cid = _create(owner, "public", [ids["guest"]]).json()["id"]

    assert owner.delete(f"{_BASE}/channels/{cid}/members/{ids['guest']}").status_code == 400


def test_a_missing_and_a_hidden_channel_answer_alike(app: TestClient, ids: dict[str, str]) -> None:
    """Revoking or removing in a hidden channel answers exactly as for a missing one."""
    cid = _private(app, ids, [ids["guest"]])
    mallory = _as(app, ids["mallory"])

    for tail in (f"invitations/{ids['guest']}", f"members/{ids['owner']}"):
        hidden = mallory.delete(f"{_BASE}/channels/{cid}/{tail}")
        missing = mallory.delete(f"{_BASE}/channels/ch_missing/{tail}")
        assert hidden.status_code == missing.status_code == 404
        assert hidden.json() == missing.json()
    hidden_leave = mallory.post(f"{_BASE}/channels/{cid}/leave")
    missing_leave = mallory.post(f"{_BASE}/channels/ch_missing/leave")
    assert hidden_leave.status_code == missing_leave.status_code == 404
    assert hidden_leave.json() == missing_leave.json()


def test_an_archived_private_channel_stays_hidden_and_keeps_the_invitation(
    app: TestClient, ids: dict[str, str]
) -> None:
    """Joining an archived private channel tells an outsider nothing; an invitee keeps theirs."""
    owner, guest, mallory = (_as(app, ids[r]) for r in ("owner", "guest", "mallory"))
    cid = _private(app, ids, [ids["guest"]])
    owner.post(f"{_BASE}/channels/{cid}/archive")

    outsider = mallory.post(f"{_BASE}/channels/{cid}/join")
    missing = mallory.post(f"{_BASE}/channels/ch_missing/join")
    assert outsider.status_code == missing.status_code == 404
    assert outsider.json() == missing.json()
    assert guest.post(f"{_BASE}/channels/{cid}/join").status_code == 400
    assert guest.get(f"{_BASE}/invitations").json()["count"] == 1


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_user_id_is_refused(app: TestClient, ids: dict[str, str], blank: str) -> None:
    """Neither channel creation nor an invitation accepts a blank user id."""
    owner = _as(app, ids["owner"])
    cid = _private(app, ids)

    assert _create(owner, "private", [blank]).status_code == 422
    assert _create(owner, "direct", [blank]).status_code == 422
    assert (
        owner.post(f"{_BASE}/channels/{cid}/invitations", json={"user_id": blank}).status_code
        == 422
    )
