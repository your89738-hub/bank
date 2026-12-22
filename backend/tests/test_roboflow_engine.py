"""Roboflow-hosted EasyOCR assist and its local fallback (D53). No network is used."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request

import pytest

from app.core.config import Settings, settings
from app.services.engine import EngineFailure
from app.services.extraction_validation import parse_engine_result
from app.services.gemini_engine import FieldCrop, build_extraction_engine
from app.services.roboflow_engine import (
    HttpRoboflowClient,
    RoboflowClientError,
    RoboflowExtractionEngine,
    parse_roboflow_text,
)
from tests.fakes import FakeExtractionEngine, make_engine_result

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class FakeRoboflowClient:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.response = response if response is not None else {"fields": {}}
        self.error = error
        self.calls: list[dict] = []

    def read_fields(self, crops, *, model: str):
        self.calls.append({"crops": list(crops), "model": model})
        if self.error is not None:
            raise self.error
        return self.response


def _crop(name: str = "full_name", **overrides) -> FieldCrop:
    values = {
        "field": name,
        "kind": "handwriting",
        "label": "Full name",
        "mime_type": "image/png",
        "data": PNG_SIGNATURE + b"crop",
        "box": {"x": 1, "y": 2, "width": 30, "height": 10},
    }
    values.update(overrides)
    return FieldCrop(**values)


def _engine_fixtures(monkeypatch):
    pytest.importorskip("cv2")
    pytest.importorskip("numpy")
    engine_dir = settings.ai_engine_path
    if not engine_dir.is_dir():
        pytest.skip("ai-engine directory is not available")
    monkeypatch.syspath_prepend(str(engine_dir))
    from pipeline.template import load_template
    from tools.synthetic_form import render_scan

    return engine_dir, load_template(), render_scan


def test_roboflow_engine_reads_text_normalises_digits_and_skips_checkboxes(
    monkeypatch,
) -> None:
    engine_dir, template, render_scan = _engine_fixtures(monkeypatch)
    scan = render_scan({"date_of_birth": "1990-04-12"}, seed=9, template=template)
    client = FakeRoboflowClient(
        {
            "fields": {
                "full_name": {"value": "U Aung", "confidence": 0.8},
                "date_of_birth": {"value": "12041990", "confidence": 0.9},
                "account_type": {"value": "Savings", "confidence": 0.9},
                "gender": {"value": "Male", "confidence": 0.9},
            }
        }
    )
    engine = RoboflowExtractionEngine(
        client,  # type: ignore[arg-type]
        model="workspace/easyocr-demo",
        engine_dir=engine_dir,
        local_engine=FakeExtractionEngine(),
    )

    parsed = parse_engine_result(engine.extract(scan))

    assert parsed.engine_version.endswith("+roboflow")
    assert parsed.fields.full_name == "U Aung"
    assert parsed.fields.date_of_birth is not None
    assert parsed.fields.date_of_birth.isoformat() == "1990-04-12"
    assert parsed.fields.account_type is None
    assert parsed.fields.gender is None
    assert "handwriting_suggested:full_name" in parsed.warnings
    assert parsed.image["page"]["provider"] == "roboflow"
    assert parsed.image["page"]["method"] == "roboflow_field_crops"
    assert parsed.image["page"]["model"] == "workspace/easyocr-demo"

    crops = client.calls[0]["crops"]
    fields = {crop.field for crop in crops}
    assert "account_type" not in fields  # OCR cannot read a check mark
    assert "gender" not in fields
    assert "date_of_birth" in fields
    assert "full_name" in fields


def test_roboflow_bad_dates_and_digits_are_dropped(monkeypatch) -> None:
    engine_dir, template, render_scan = _engine_fixtures(monkeypatch)
    scan = render_scan({}, seed=10, template=template)
    client = FakeRoboflowClient(
        {
            "fields": {
                "date_of_birth": {"value": "31-02-2000", "confidence": 0.9},
                "form_date": {"value": "17/12", "confidence": 0.9},
                "full_name": {"value": "x" * 500, "confidence": 0.9},
            }
        }
    )
    engine = RoboflowExtractionEngine(
        client, model="m", engine_dir=engine_dir, fallback=False  # type: ignore[arg-type]
    )

    parsed = parse_engine_result(engine.extract(scan))

    assert parsed.fields.date_of_birth is None
    assert parsed.fields.form_date is None
    assert parsed.fields.full_name is None
    assert parsed.warnings == []


def test_roboflow_failure_falls_back_or_raises(monkeypatch) -> None:
    engine_dir, template, render_scan = _engine_fixtures(monkeypatch)
    scan = render_scan({}, seed=11, template=template)
    local = FakeExtractionEngine(make_engine_result(template_version="v2-mcb-2026"))
    fallback = RoboflowExtractionEngine(
        FakeRoboflowClient(error=RoboflowClientError("secret detail")),  # type: ignore[arg-type]
        model="m",
        engine_dir=engine_dir,
        local_engine=local,  # type: ignore[arg-type]
        fallback=True,
    )

    result = fallback.extract(scan)

    assert local.calls == 1
    assert "gemini_fallback_local" in result["warnings"]
    assert result["image"]["page"]["fallback_from"] == "gemini"

    strict = RoboflowExtractionEngine(
        FakeRoboflowClient(error=RoboflowClientError("secret detail")),  # type: ignore[arg-type]
        model="m",
        engine_dir=engine_dir,
        fallback=False,
    )
    with pytest.raises(EngineFailure) as caught:
        strict.extract(scan)
    assert "RoboflowClientError" in str(caught.value)
    assert "secret detail" not in str(caught.value)


def test_roboflow_text_parser_accepts_nested_outputs() -> None:
    payload = {
        "outputs": [
            {
                "predictions": [
                    {"text": "Aung", "confidence": 0.8},
                    {"text": "Aung", "score": 0.6},
                ]
            }
        ]
    }
    assert parse_roboflow_text(payload) == ("Aung Aung", 0.7)
    assert parse_roboflow_text("  Aung  ") == ("Aung", None)
    with pytest.raises(RoboflowClientError):
        parse_roboflow_text({"outputs": [{"image": {"width": 10}}]})
    with pytest.raises(RoboflowClientError):
        parse_roboflow_text("   ")


class _FakeHttpResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None

    def read(self) -> bytes:
        return self._payload


def test_http_client_builds_bearer_request_without_the_key_in_the_url() -> None:
    client = HttpRoboflowClient(
        api_key="roboflow-secret-key",
        base_url="https://serverless.roboflow.com/",
        workspace="aung-ko-minn",
        workflow_id="easyocr-demo",
    )

    request = client.build_request(_crop())

    assert (
        request.full_url
        == "https://serverless.roboflow.com/aung-ko-minn/workflows/easyocr-demo"
    )
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer roboflow-secret-key"
    assert "roboflow-secret-key" not in request.full_url
    body = json.loads(request.data.decode("utf-8"))
    assert body["inputs"]["image"]["type"] == "base64"
    assert base64.b64decode(body["inputs"]["image"]["value"]) == _crop().data


def test_http_client_parses_and_maps_failures(monkeypatch) -> None:
    client = HttpRoboflowClient(
        api_key="roboflow-secret-key",
        base_url="https://serverless.roboflow.com",
        workspace="aung-ko-minn",
        workflow_id="easyocr-demo",
    )
    payload = json.dumps(
        {"outputs": [{"text": "Aung", "confidence": 0.9}]}
    ).encode()
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout: _FakeHttpResponse(payload),
    )
    assert client.read_fields([_crop()], model="unused") == {
        "fields": {"full_name": {"value": "Aung", "confidence": 0.9}}
    }

    def http_error(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "denied", None, None)

    monkeypatch.setattr(urllib.request, "urlopen", http_error)
    with pytest.raises(RoboflowClientError) as caught:
        client.read_fields([_crop()], model="unused")
    assert "HTTP 401" in str(caught.value)
    assert "roboflow-secret-key" not in str(caught.value)

    def url_error(request, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", url_error)
    with pytest.raises(RoboflowClientError, match="URLError"):
        client.read_fields([_crop()], model="unused")

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout: _FakeHttpResponse(b"not-json"),
    )
    with pytest.raises(RoboflowClientError, match="invalid JSON"):
        client.read_fields([_crop()], model="unused")


def test_http_client_requires_key_workspace_and_https() -> None:
    with pytest.raises(RoboflowClientError, match="API key"):
        HttpRoboflowClient(
            api_key="", base_url="https://x", workspace="w", workflow_id="f"
        ).build_request(_crop())
    with pytest.raises(RoboflowClientError, match="workspace"):
        HttpRoboflowClient(
            api_key="k", base_url="https://x", workspace="", workflow_id="f"
        ).build_request(_crop())
    with pytest.raises(RoboflowClientError, match="https"):
        HttpRoboflowClient(
            api_key="k", base_url="http://x", workspace="w", workflow_id="f"
        ).build_request(_crop())


def _production(**overrides: object) -> Settings:
    values = {
        "environment": "production",
        "jwt_secret": "a-very-long-random-production-jwt-secret-value",
        "mongodb_uri": "mongodb+srv://cluster.example.net/?retryWrites=true&w=majority",
        "mongodb_user": "openflow-app",
        "mongodb_password": "mongo-secret-password",
        "field_encryption_key": base64.b64encode(b"k" * 32).decode(),
        "redis_url": "redis://:redis-secret@redis:6379/0",
        "storage_backend": "local",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_roboflow_production_validation_and_mutual_exclusion() -> None:
    _production(
        roboflow_enabled=True,
        roboflow_api_key="roboflow-secret-key-value",
        roboflow_workspace="aung-ko-minn",
        roboflow_workflow_id="easyocr-demo",
    ).validate_production()

    with pytest.raises(RuntimeError, match="ROBOFLOW_API_KEY"):
        _production(
            roboflow_enabled=True,
            roboflow_workspace="w",
            roboflow_workflow_id="f",
        ).validate_production()
    with pytest.raises(RuntimeError, match="ROBOFLOW_WORKSPACE"):
        _production(
            roboflow_enabled=True,
            roboflow_api_key="key",
            roboflow_workflow_id="f",
        ).validate_production()
    with pytest.raises(RuntimeError, match="ROBOFLOW_WORKFLOW_ID"):
        _production(
            roboflow_enabled=True,
            roboflow_api_key="key",
            roboflow_workspace="w",
        ).validate_production()
    with pytest.raises(RuntimeError, match="https"):
        _production(
            roboflow_enabled=True,
            roboflow_api_key="key",
            roboflow_workspace="w",
            roboflow_workflow_id="f",
            roboflow_api_base="http://x",
        ).validate_production()
    with pytest.raises(RuntimeError, match="placeholder"):
        _production(
            roboflow_enabled=True,
            roboflow_api_key="change-me-key",
            roboflow_workspace="w",
            roboflow_workflow_id="f",
        ).validate_production()
    with pytest.raises(RuntimeError, match="only one"):
        _production(
            gemini_enabled=True,
            gemini_api_key="gemini-key",
            gemini_model="gemini-test",
            roboflow_enabled=True,
            roboflow_api_key="roboflow-key",
            roboflow_workspace="w",
            roboflow_workflow_id="f",
        ).validate_production()


def test_require_roboflow_only_checks_when_enabled() -> None:
    Settings(roboflow_enabled=False).require_roboflow()
    Settings(
        roboflow_enabled=True,
        roboflow_api_key="key",
        roboflow_workspace="w",
        roboflow_workflow_id="f",
    ).require_roboflow()
    with pytest.raises(RuntimeError, match="ROBOFLOW_API_KEY"):
        Settings(
            roboflow_enabled=True, roboflow_workspace="w", roboflow_workflow_id="f"
        ).require_roboflow()


def test_build_extraction_engine_selects_roboflow_when_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "gemini_enabled", False)
    monkeypatch.setattr(settings, "roboflow_enabled", True)
    monkeypatch.setattr(settings, "roboflow_api_key", "roboflow-secret-key")
    monkeypatch.setattr(settings, "roboflow_workspace", "aung-ko-minn")
    monkeypatch.setattr(settings, "roboflow_workflow_id", "easyocr-demo")
    engine = build_extraction_engine()
    assert isinstance(engine, RoboflowExtractionEngine)
    assert engine._model == "aung-ko-minn/easyocr-demo"  # type: ignore[attr-defined]
    assert isinstance(engine._client, HttpRoboflowClient)  # type: ignore[attr-defined]
    assert engine._local is not None  # type: ignore[attr-defined]
