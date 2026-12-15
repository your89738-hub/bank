"""Credential-layout tests. No network access: they never open a connection."""

import pytest

from app.core import db
from app.core.config import settings

EMBEDDED = "mongodb+srv://user:secret@cluster.example.net/?retryWrites=true"
SPLIT = "mongodb+srv://cluster.example.net/?retryWrites=true"


def test_embedded_credentials_are_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "mongodb_uri", EMBEDDED)

    assert db.has_embedded_credentials() is True


def test_split_credentials_are_not_treated_as_embedded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "mongodb_uri", SPLIT)

    assert db.has_embedded_credentials() is False


def test_at_sign_in_path_is_not_mistaken_for_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "mongodb_uri", "mongodb://cluster.example.net/a@b")

    assert db.has_embedded_credentials() is False


def test_missing_uri_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "mongodb_uri", "")

    with pytest.raises(RuntimeError, match="OPENFLOW_MONGODB_URI"):
        settings.require_mongodb()


def test_missing_credentials_fail_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "mongodb_uri", SPLIT)
    monkeypatch.setattr(settings, "mongodb_user", "")
    monkeypatch.setattr(settings, "mongodb_password", "")

    with pytest.raises(RuntimeError, match="OPENFLOW_MONGODB_USER"):
        settings.require_credentials()


def test_embedded_uri_needs_no_separate_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "mongodb_uri", EMBEDDED)
    monkeypatch.setattr(settings, "mongodb_user", "")
    monkeypatch.setattr(settings, "mongodb_password", "")

    settings.require_mongodb()
    assert db.has_embedded_credentials() is True
