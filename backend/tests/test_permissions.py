"""Authorization rules: admin-only access and owner scoping (§4, D11, D22)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.core.permissions import owner_scope, require_admin
from tests.fakes import ADMIN_ID, OWNER_ID, make_admin, make_user


def test_admin_passes_the_admin_check() -> None:
    admin = make_admin().to_public()

    assert require_admin(admin) is admin


def test_general_user_is_forbidden() -> None:
    clerk = make_user().to_public()

    with pytest.raises(HTTPException) as caught:
        require_admin(clerk)

    assert caught.value.status_code == 403


def test_admin_sees_every_record() -> None:
    assert owner_scope(make_admin().to_public()) == {}


def test_general_user_is_scoped_to_their_own_records() -> None:
    assert owner_scope(make_user().to_public()) == {"created_by": OWNER_ID}


def test_scope_uses_the_users_own_id_not_a_constant() -> None:
    other = make_user(user_id=ADMIN_ID, email="other@example.com").to_public()

    assert owner_scope(other) == {"created_by": ADMIN_ID}
