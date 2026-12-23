"""Admin training-pool export script (D50). No network is used."""

from __future__ import annotations

import importlib.util
import json
import urllib.error
from pathlib import Path
from types import ModuleType
from typing import Self

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "export-training-pool.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("export_training_pool", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200) -> None:
        self.body = body
        self.status = status

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args) -> None:
        return None

    def read(self) -> bytes:
        return self.body

    def close(self) -> None:
        return None


class FakeOpener:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request, timeout=None):
        del timeout
        self.requests.append(request)
        return self.responses.pop(0)


def test_export_signs_in_reads_stats_and_saves_the_zip(tmp_path: Path) -> None:
    module = load_script()
    opener = FakeOpener(
        [
            FakeResponse(json.dumps({"access_token": "token-1"}).encode()),
            FakeResponse(json.dumps({"total": 2, "approved": 2}).encode()),
            FakeResponse(b"PK\x03\x04zip-bytes"),
        ]
    )
    output = tmp_path / "approved.zip"

    result = module.export_training_pool(
        base_url="https://bank.example.com/",
        email="ADMIN@Example.com",
        password="secret-password",
        output=output,
        opener=opener,
    )

    assert output.read_bytes() == b"PK\x03\x04zip-bytes"
    assert result["size_bytes"] == len(b"PK\x03\x04zip-bytes")
    assert result["stats"] == {"total": 2, "approved": 2}
    login, stats, export = opener.requests
    assert login.full_url == "https://bank.example.com/api/auth/login"
    assert login.get_method() == "POST"
    assert json.loads(login.data) == {
        "email": "admin@example.com",
        "password": "secret-password",
    }
    assert stats.full_url == "https://bank.example.com/api/training/stats"
    assert stats.get_header("Authorization") == "Bearer token-1"
    assert export.full_url == "https://bank.example.com/api/training/export"
    for request in (stats, export):
        assert "secret-password" not in request.full_url
        assert "secret-password" not in str(request.headers)
        assert "token-1" not in request.full_url


def test_output_inside_the_repository_is_refused(tmp_path: Path) -> None:
    module = load_script()
    repository = Path(__file__).resolve().parents[2]
    with pytest.raises(ValueError, match="inside the repository"):
        module.export_training_pool(
            base_url="https://bank.example.com",
            email="admin@example.com",
            password="secret-password",
            output=repository / "approved.zip",
            opener=FakeOpener([]),
        )


def test_base_url_must_be_https_except_for_localhost() -> None:
    module = load_script()
    assert module.normalise_base_url("https://bank.example.com/") == "https://bank.example.com"
    assert module.normalise_base_url("http://localhost:8000") == "http://localhost:8000"
    assert module.normalise_base_url("http://127.0.0.1:8000/") == "http://127.0.0.1:8000"
    with pytest.raises(ValueError, match="https"):
        module.normalise_base_url("http://bank.example.com")
    with pytest.raises(ValueError):
        module.normalise_base_url("bank.example.com")


def test_http_and_network_errors_are_mapped_without_secrets() -> None:
    module = load_script()
    body = json.dumps({"detail": "Administrator only"}).encode()
    http_error = urllib.error.HTTPError(
        "https://bank.example.com/api/training/export",
        403,
        "forbidden",
        None,
        FakeResponse(body),  # type: ignore[arg-type]
    )

    def raises_http(request, timeout=None):
        raise http_error

    with pytest.raises(module.ApiError) as caught:
        module._request(
            raises_http,
            "GET",
            "https://bank.example.com/api/training/export",
            token="token-1",
        )
    message = str(caught.value)
    assert "HTTP 403" in message
    assert "Administrator only" in message
    assert "token-1" not in message

    def raises_network(request, timeout=None):
        raise urllib.error.URLError(ConnectionRefusedError())

    with pytest.raises(module.ApiError, match="ConnectionRefusedError"):
        module._request(raises_network, "GET", "https://bank.example.com/health")


def test_login_without_a_token_and_a_non_zip_export_fail(tmp_path: Path) -> None:
    module = load_script()
    opener = FakeOpener([FakeResponse(b"{}")])
    with pytest.raises(module.ApiError, match="access token"):
        module.export_training_pool(
            base_url="https://bank.example.com",
            email="admin@example.com",
            password="secret-password",
            output=tmp_path / "out.zip",
            opener=opener,
        )

    opener = FakeOpener(
        [
            FakeResponse(json.dumps({"access_token": "token-1"}).encode()),
            FakeResponse(b"not-a-zip"),
        ]
    )
    output = tmp_path / "bad.zip"
    with pytest.raises(module.ApiError, match="ZIP"):
        module.export_training_pool(
            base_url="https://bank.example.com",
            email="admin@example.com",
            password="secret-password",
            output=output,
            opener=opener,
            include_stats=False,
        )
    assert not output.exists()
