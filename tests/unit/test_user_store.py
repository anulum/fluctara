# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import pytest

from fluctara.platform.store import UserStore


def _store():
    return UserStore(":memory:")


def test_create_user():
    s = _store()
    u = s.create_user("a@b.com", "Alice", "password123")
    assert u.email == "a@b.com"
    assert u.display_name == "Alice"
    assert len(u.id) == 16


def test_get_by_id():
    s = _store()
    u = s.create_user("a@b.com", "Alice", "pw")
    found = s.get_user(u.id)
    assert found is not None
    assert found.id == u.id


def test_get_by_email():
    s = _store()
    s.create_user("a@b.com", "Alice", "pw")
    found = s.get_by_email("a@b.com")
    assert found is not None
    assert found.email == "a@b.com"


def test_duplicate_email_fails():
    s = _store()
    s.create_user("a@b.com", "Alice", "pw")
    with pytest.raises(ValueError, match="already exists"):
        s.create_user("a@b.com", "Bob", "pw2")


def test_update_preferences():
    s = _store()
    u = s.create_user("a@b.com", "Alice", "pw")
    updated = s.update_preferences(u.id, {"theme": "dark"})
    assert updated.preferences == {"theme": "dark"}


def test_delete_user():
    s = _store()
    u = s.create_user("a@b.com", "Alice", "pw")
    assert s.delete_user(u.id) is True
    assert s.get_user(u.id) is None


def test_verify_password_correct():
    s = _store()
    s.create_user("a@b.com", "Alice", "secret")
    user = s.verify_password("a@b.com", "secret")
    assert user is not None
    assert user.email == "a@b.com"


def test_verify_password_incorrect():
    s = _store()
    s.create_user("a@b.com", "Alice", "secret")
    assert s.verify_password("a@b.com", "wrong") is None


def test_list_users():
    s = _store()
    s.create_user("a@b.com", "Alice", "pw")
    s.create_user("b@c.com", "Bob", "pw")
    users = s.list_users()
    assert len(users) == 2
