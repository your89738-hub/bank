"""Gemini crop assist and its local fallback (D52). No network is used."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from PIL import Image

from app.core.config import Settings, settings
from app.models.enums import Branch, IssueSeverity
from app.services.engine import EngineFailure, EngineInputError, LocalExtractionEngine
from app.services.extraction_validation import parse_engine_result, validate_extraction
from app.services.gemini_engine import (
    FieldCrop,
    GeminiClientError,
    GeminiExtractionEngine,
    HttpGeminiClient,
    build_extraction_engine,
    build_prompt,
    parse_response_text,
)
from tests.fakes import FakeExtractionEngine, make_engine_result

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class FakeClient:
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
    pytest.importorskip("PIL")
    engine_dir = settings.ai_engine_path
    if not engine_dir.is_dir():
        pytest.skip("ai-engine directory is not available")
    monkeypatch.syspath_prepend(str(engine_dir))
    from pipeline.template import load_template
    from tools.synthetic_form import render_scan

    return engine_dir, load_template(), render_scan


def test_gemini_engine_sends_only_field_crops_and_assembles_the_contract(
    monkeypatch,
) -> None:
    engine_dir, template, render_scan = _engine_fixtures(monkeypatch)
    scan = render_scan(
        {
            "date_of_birth": "1990-04-12",
            "account_type": "Call",
            "currency": "MMK",
        },
        seed=7,
        template=template,
    )
    client = FakeClient(
        {
            "fields": {
                "account_type": {"value": "Call", "confidence": 0.9},
                "full_name": {"value": "U Aung", "confidence": 0.8},
                "address": {"value": "No. 1", "confidence": 0.7},
                "date_of_birth": {"value": "1990-04-12", "confidence": 0.9},
                "phone_number": {"value": "09771234567", "confidence": 0.9},
                "gender": {"value": "NotAVocabularyValue", "confidence": 0.9},
                "branch": {"value": "Yangon", "confidence": 0.9},
            }
        }
    )
    local = FakeExtractionEngine()
    engine = GeminiExtractionEngine(
        client,
        model="gemini-test",
        engine_dir=engine_dir,
        local_engine=local,  # type: ignore[arg-type]
    )

    raw = engine.extract(scan)
    parsed = parse_engine_result(raw)

    assert parsed.engine_version.endswith("+gemini")
    assert parsed.template_version == "v2-mcb-2026"
    assert parsed.fields.account_type is not None
    assert parsed.fields.account_type.value == "Call"
    assert parsed.fields.full_name == "U Aung"
    assert parsed.fields.address == "No. 1"
    assert parsed.fields.phone_number is None
    assert parsed.fields.gender is None
    assert parsed.fields.branch is None
    assert "handwriting_suggested:full_name" in parsed.warnings
    assert "handwriting_suggested:address" in parsed.warnings
    assert parsed.image["page"]["method"] == "gemini_field_crops"
    assert parsed.image["page"]["provider"] == "gemini"
    assert parsed.image["page"]["model"] == "gemini-test"
    assert parsed.image["page"]["local_alignment_method"] in {
        "quad",
        "ink_bbox",
        "full_frame",
    }
    assert parsed.confidence.full_name is not None
    assert parsed.confidence.full_name <= 0.8

    crops = client.calls[0]["crops"]
    assert crops
    assert len(crops) == len(parsed.field_boxes)
    assert {crop.field for crop in crops} == set(parsed.field_boxes)
    assert "phone_number" not in {crop.field for crop in crops}
    assert "branch" not in {crop.field for crop in crops}
    for crop in crops:
        assert crop.mime_type == "image/png"
        assert crop.data.startswith(PNG_SIGNATURE)
        # Data minimisation: every crop is a field box, never the whole page.
        assert crop.box["width"] < template.width or crop.box["height"] < template.height
    assert local.calls == 0  # the primary engine succeeded

    report = validate_extraction(
        parsed, uploader_branch=Branch.MEIKTILA, today=date(2026, 12, 18)
    ).validation
    issues = {(issue.field, issue.code, issue.severity) for issue in report.issues}
    assert ("full_name", "handwriting_suggested", IssueSeverity.WARNING) in issues
    assert ("full_name", "human_verification_required", IssueSeverity.WARNING) in issues


def test_invalid_model_items_are_dropped_not_trusted(monkeypatch) -> None:
    engine_dir, template, render_scan = _engine_fixtures(monkeypatch)
    scan = render_scan({"account_type": "Savings"}, seed=3, template=template)
    client = FakeClient(
        {
            "fields": {
                "account_type": {"value": "Savings", "confidence": True},
                "currency": {"value": "MMK", "confidence": 1.5},
                "gender": {"value": "Male", "confidence": -0.1},
                "date_of_birth": {"value": "1990-13-40", "confidence": 0.9},
                "form_date": {"value": "17/12/2026", "confidence": 0.9},
                "full_name": {"value": 123, "confidence": 0.9},
                "unknown_field": {"value": "x", "confidence": 0.9},
                "marital_status": "not-an-object",
            }
        }
    )
    engine = GeminiExtractionEngine(
        client, model="gemini-test", engine_dir=engine_dir, fallback=False
    )

    parsed = parse_engine_result(engine.extract(scan))

    assert all(value is None for value in parsed.fields.model_dump().values())
    assert parsed.warnings == []


def test_unreliable_page_falls_back_to_the_local_engine(monkeypatch) -> None:
    engine_dir, _, _ = _engine_fixtures(monkeypatch)
    tiny = Image.new("L", (120, 120), 255)
    buffer = BytesIO()
    tiny.save(buffer, format="PNG")
    client = FakeClient({"fields": {"account_type": {"value": "Savings", "confidence": 0.9}}})
    local = FakeExtractionEngine(make_engine_result(template_version="v2-mcb-2026"))
    engine = GeminiExtractionEngine(
        client,
        model="gemini-test",
        engine_dir=engine_dir,
        local_engine=local,  # type: ignore[arg-type]
        fallback=True,
    )

    result = engine.extract(buffer.getvalue())

    assert client.calls == []
    assert local.calls == 1
    assert "gemini_fallback_local" in result["warnings"]
    assert result["image"]["page"]["fallback_from"] == "gemini"


def test_no_fallback_raises_engine_failure_on_unreliable_page(monkeypatch) -> None:
    engine_dir, _, _ = _engine_fixtures(monkeypatch)
    tiny = Image.new("L", (120, 120), 255)
    buffer = BytesIO()
    tiny.save(buffer, format="PNG")
    engine = GeminiExtractionEngine(
        FakeClient(), model="gemini-test", engine_dir=engine_dir, fallback=False
    )

    with pytest.raises(EngineFailure):
        engine.extract(buffer.getvalue())


def test_client_failure_falls_back_or_raises_without_leaking_details(monkeypatch) -> None:
    engine_dir, template, render_scan = _engine_fixtures(monkeypatch)
    scan = render_scan({}, seed=4, template=template)
    secret_detail = "key=super-secret-value"
    local = FakeExtractionEngine(make_engine_result(template_version="v2-mcb-2026"))
    fallback_engine = GeminiExtractionEngine(
        FakeClient(error=GeminiClientError(secret_detail)),
        model="gemini-test",
        engine_dir=engine_dir,
        local_engine=local,  # type: ignore[arg-type]
        fallback=True,
    )

    result = fallback_engine.extract(scan)

    assert local.calls == 1
    assert "gemini_fallback_local" in result["warnings"]
    assert secret_detail not in json.dumps(result)

    strict_engine = GeminiExtractionEngine(
        FakeClient(error=GeminiClientError(secret_detail)),
        model="gemini-test",
        engine_dir=engine_dir,
        fallback=False,
    )
    with pytest.raises(EngineFailure) as caught:
        strict_engine.extract(scan)
    assert "GeminiClientError" in str(caught.value)
    assert secret_detail not in str(caught.value)


def test_training_capture_stays_local() -> None:
    local = FakeExtractionEngine()
    local.capture_samples = [
        {"field": "full_name", "kind": "handwriting", "label": "Aung", "crop_png": PNG_SIGNATURE}
    ]
    engine = GeminiExtractionEngine(FakeClient(), model="gemini-test", local_engine=local)  # type: ignore[arg-type]

    assert engine.capture_training_samples(b"image", {"full_name": "Aung"}) == local.capture_samples
    assert local.capture_calls[0]["image"] == b"image"
    assert GeminiExtractionEngine(FakeClient(), model="m").capture_training_samples(b"x", {}) == []


def test_prompt_lists_fields_options_and_rules() -> None:
    crops = [
        _crop("account_type", kind="checkbox_group", options=("Savings", "Current")),
        _crop("date_of_birth", kind="date_digits", label="Date of birth"),
        _crop("initial_deposit", kind="integer_digits"),
    ]
    prompt = build_prompt(crops)

    assert "account_type (Full name)" in prompt
    assert "allowed values: Savings, Current" in prompt
    assert "YYYY-MM-DD" in prompt
    assert "whole number" in prompt
    assert "never guess" in prompt
    assert "1. account_type" in prompt and "3. initial_deposit" in prompt


class _FakeHttpResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None

    def read(self) -> bytes:
        return self._payload


def _gemini_payload(text: str) -> bytes:
    return json.dumps(
        {"candidates": [{"content": {"parts": [{"text": text}]}}]}
    ).encode("utf-8")


def test_http_client_builds_a_minimal_https_request_without_the_key_in_the_url() -> None:
    client = HttpGeminiClient(
        api_key="secret-key-value",
        base_url="https://example.invalid/v1beta/",
    )

    request = client.build_request([_crop()], model="gemini-test")

    assert request.full_url == "https://example.invalid/v1beta/models/gemini-test:generateContent"
    assert request.get_method() == "POST"
    assert request.get_header("X-goog-api-key") == "secret-key-value"
    assert "secret-key-value" not in request.full_url
    body = json.loads(request.data.decode("utf-8"))
    parts = body["contents"][0]["parts"]
    assert "Fields:" in parts[0]["text"]
    assert parts[1]["inline_data"]["mime_type"] == "image/png"
    assert base64.b64decode(parts[1]["inline_data"]["data"]) == _crop().data
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["temperature"] == 0.0
    assert urlsplit(request.full_url).scheme == "https"


def test_http_client_reads_candidates_and_maps_failures(monkeypatch) -> None:
    client = HttpGeminiClient(api_key="k" * 20, base_url="https://example.invalid")
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout: _FakeHttpResponse(_gemini_payload('{"fields": {}}')),
    )
    assert client.read_fields([_crop()], model="gemini-test") == {"fields": {}}

    def http_error(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "quota", None, None)

    monkeypatch.setattr(urllib.request, "urlopen", http_error)
    with pytest.raises(GeminiClientError) as caught:
        client.read_fields([_crop()], model="gemini-test")
    assert "HTTP 429" in str(caught.value)
    assert "k" * 20 not in str(caught.value)

    def url_error(request, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", url_error)
    with pytest.raises(GeminiClientError, match="URLError"):
        client.read_fields([_crop()], model="gemini-test")

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout: _FakeHttpResponse(b"not-json"),
    )
    with pytest.raises(GeminiClientError, match="invalid JSON"):
        client.read_fields([_crop()], model="gemini-test")

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout: _FakeHttpResponse(json.dumps({"candidates": []}).encode()),
    )
    with pytest.raises(GeminiClientError, match="no candidates"):
        client.read_fields([_crop()], model="gemini-test")


def test_http_client_requires_key_model_and_https() -> None:
    with pytest.raises(GeminiClientError, match="API key"):
        HttpGeminiClient(api_key="", base_url="https://example.invalid").build_request(
            [_crop()], model="gemini-test"
        )
    with pytest.raises(GeminiClientError, match="model"):
        HttpGeminiClient(api_key="key", base_url="https://example.invalid").build_request(
            [_crop()], model=" "
        )
    with pytest.raises(GeminiClientError, match="https"):
        HttpGeminiClient(
            api_key="key", base_url="http://example.invalid"
        ).build_request([_crop()], model="gemini-test")


def test_fenced_and_invalid_response_text() -> None:
    assert parse_response_text('```json\n{"fields": {}}\n```') == {"fields": {}}
    with pytest.raises(GeminiClientError):
        parse_response_text("```json\nnot json\n```")
    with pytest.raises(GeminiClientError):
        parse_response_text("[]")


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


def test_gemini_production_validation_requires_key_model_and_https() -> None:
    _production(
        gemini_enabled=True,
        gemini_api_key="gemini-secret-key-value",
        gemini_model="gemini-test",
    ).validate_production()

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        _production(gemini_enabled=True, gemini_model="gemini-test").validate_production()
    with pytest.raises(RuntimeError, match="GEMINI_MODEL"):
        _production(
            gemini_enabled=True, gemini_api_key="gemini-secret-key-value"
        ).validate_production()
    with pytest.raises(RuntimeError, match="https"):
        _production(
            gemini_enabled=True,
            gemini_api_key="gemini-secret-key-value",
            gemini_model="gemini-test",
            gemini_api_base="http://example.invalid",
        ).validate_production()
    with pytest.raises(RuntimeError, match="placeholder"):
        _production(
            gemini_enabled=True,
            gemini_api_key="change-me-gemini-key",
            gemini_model="gemini-test",
        ).validate_production()


def test_require_gemini_only_checks_when_enabled() -> None:
    Settings(gemini_enabled=False).require_gemini()
    Settings(
        gemini_enabled=True,
        gemini_api_key="key",
        gemini_model="gemini-test",
    ).require_gemini()
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        Settings(gemini_enabled=True, gemini_model="gemini-test").require_gemini()
    with pytest.raises(RuntimeError, match="https"):
        Settings(
            gemini_enabled=True,
            gemini_api_key="key",
            gemini_model="gemini-test",
            gemini_api_base="http://example.invalid",
        ).require_gemini()


def test_build_extraction_engine_selects_gemini_only_when_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "gemini_enabled", False)
    assert isinstance(build_extraction_engine(), LocalExtractionEngine)

    monkeypatch.setattr(settings, "gemini_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-secret-key-value")
    monkeypatch.setattr(settings, "gemini_model", "gemini-test")
    engine = build_extraction_engine()
    assert isinstance(engine, GeminiExtractionEngine)
    assert engine._model == "gemini-test"  # type: ignore[attr-defined]
    assert isinstance(engine._client, HttpGeminiClient)  # type: ignore[attr-defined]
    assert engine._local is not None  # type: ignore[attr-defined]


def test_engine_dir_override_is_resolved(tmp_path: Path) -> None:
    engine = GeminiExtractionEngine(FakeClient(), model="m", engine_dir=tmp_path)
    assert engine.engine_dir == tmp_path.resolve()


def test_overlong_or_malformed_values_are_dropped_before_the_backend_model(
    monkeypatch,
) -> None:
    engine_dir, template, render_scan = _engine_fixtures(monkeypatch)
    scan = render_scan({}, seed=6, template=template)
    client = FakeClient(
        {
            "fields": {
                "full_name": {"value": "x" * 500, "confidence": 0.9},
                "address": {"value": "y" * 500, "confidence": 0.9},
                "account_type": {"value": "Savings", "confidence": 0.9},
            }
        }
    )
    engine = GeminiExtractionEngine(
        client, model="gemini-test", engine_dir=engine_dir, fallback=False
    )

    parsed = parse_engine_result(engine.extract(scan))

    assert parsed.fields.full_name is None
    assert parsed.fields.address is None
    assert parsed.fields.account_type is not None
    assert "handwriting_suggested:full_name" not in parsed.warnings
    assert "handwriting_suggested:address" not in parsed.warnings


def test_undecodable_image_maps_to_input_error(monkeypatch) -> None:
    engine_dir, _, _ = _engine_fixtures(monkeypatch)
    engine = GeminiExtractionEngine(
        FakeClient(), model="gemini-test", engine_dir=engine_dir, fallback=False
    )

    with pytest.raises(EngineInputError):
        engine.extract(b"definitely not an image")


def test_crop_count_and_size_caps_are_enforced(monkeypatch) -> None:
    engine_dir, template, render_scan = _engine_fixtures(monkeypatch)
    scan = render_scan({}, seed=8, template=template)
    client = FakeClient({"fields": {}})
    capped = GeminiExtractionEngine(
        client,
        model="gemini-test",
        engine_dir=engine_dir,
        fallback=False,
        max_crops=2,
    )

    capped.extract(scan)

    assert len(client.calls[0]["crops"]) == 2

    strict = GeminiExtractionEngine(
        FakeClient(),
        model="gemini-test",
        engine_dir=engine_dir,
        fallback=False,
        max_crop_bytes=1,
    )
    with pytest.raises(EngineFailure, match="size cap"):
        strict.extract(scan)
