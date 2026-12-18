"""Adapter between the backend and the local Phase 6 extraction engine (D39, D40)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.core.config import settings
from app.services import engine as engine_module
from app.services.engine import (
    EngineFailure,
    EngineInputError,
    LocalExtractionEngine,
    load_local_extract_form,
)
from app.services.extraction_validation import parse_engine_result


class _Result:
    def __init__(self, payload: object) -> None:
        self._payload = payload

    def to_dict(self) -> object:
        return self._payload


class ImageDecodeError(Exception):
    """Same class name as the engine's decode error, for boundary mapping."""


def test_default_engine_dir_points_at_the_repo_ai_engine(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ai_engine_dir", "")

    expected = Path(__file__).resolve().parents[2] / "ai-engine"

    assert settings.ai_engine_path == expected.resolve()


def test_configured_engine_dir_is_resolved(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "ai_engine_dir", str(tmp_path))

    assert settings.ai_engine_path == tmp_path.resolve()


def test_missing_engine_directory_is_reported_as_engine_failure(tmp_path: Path) -> None:
    with pytest.raises(EngineFailure):
        load_local_extract_form(tmp_path / "missing")


def test_local_engine_returns_the_engine_dictionary(monkeypatch, tmp_path: Path) -> None:
    payload = {"engine_version": "test", "fields": {}}
    monkeypatch.setattr(
        engine_module,
        "load_local_extract_form",
        lambda path: (lambda image: _Result(payload)),
    )

    engine = LocalExtractionEngine(tmp_path)

    assert engine.extract(b"image-bytes") == payload
    assert engine.engine_dir == tmp_path.resolve()


def test_local_engine_rejects_results_without_a_dictionary(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        engine_module,
        "load_local_extract_form",
        lambda path: (lambda image: _Result(["not", "a", "dict"])),
    )
    engine = LocalExtractionEngine(tmp_path)

    with pytest.raises(EngineFailure):
        engine.extract(b"image-bytes")

    monkeypatch.setattr(
        engine_module,
        "load_local_extract_form",
        lambda path: (lambda image: object()),
    )
    with pytest.raises(EngineFailure):
        engine.extract(b"image-bytes")


def test_decode_errors_map_to_input_errors(monkeypatch, tmp_path: Path) -> None:
    def fail(image: bytes):
        raise ImageDecodeError("cannot decode")

    monkeypatch.setattr(engine_module, "load_local_extract_form", lambda path: fail)
    engine = LocalExtractionEngine(tmp_path)

    with pytest.raises(EngineInputError) as caught:
        engine.extract(b"not-an-image")

    assert "cannot decode" not in str(caught.value)


def test_other_engine_errors_map_to_engine_failures(monkeypatch, tmp_path: Path) -> None:
    def fail(image: bytes):
        raise RuntimeError("secret details that must not leak")

    monkeypatch.setattr(engine_module, "load_local_extract_form", lambda path: fail)
    engine = LocalExtractionEngine(tmp_path)

    with pytest.raises(EngineFailure) as caught:
        engine.extract(b"not-an-image")

    assert "RuntimeError" in str(caught.value)
    assert "secret details" not in str(caught.value)


def test_local_engine_satisfies_the_backend_contract_on_a_synthetic_form(
    monkeypatch,
) -> None:
    pytest.importorskip("cv2")
    pytest.importorskip("numpy")
    pytest.importorskip("PIL")
    engine_dir = settings.ai_engine_path
    if not engine_dir.is_dir():
        pytest.skip("ai-engine directory is not available")
    monkeypatch.syspath_prepend(str(engine_dir))
    from pipeline.template import load_template
    from tools.synthetic_form import render_scan

    template = load_template()
    data = render_scan(
        {
            "date_of_birth": "1990-04-12",
            "form_date": "2026-12-17",
            "currency": "MMK",
            "account_type": "Call",
            "gender": "Female",
            "education": "Graduate",
        },
        seed=7,
        template=template,
    )

    raw = LocalExtractionEngine(engine_dir).extract(data)
    parsed = parse_engine_result(raw)

    assert parsed.fields.date_of_birth == date(1990, 4, 12)
    assert parsed.fields.form_date == date(2026, 12, 17)
    assert parsed.fields.account_type.value == "Call"
    assert parsed.fields.currency.value == "MMK"
    assert parsed.fields.gender.value == "Female"
    assert parsed.fields.education.value == "Graduate"
    # Phone/deposit are human-entered/optional on the real v2 form.
    assert parsed.fields.phone_number is None
    assert parsed.fields.initial_deposit is None
    assert parsed.nrc_digits.township is None
    assert parsed.nrc_digits.serial is None
    assert parsed.template_version == "v2-mcb-2026"
    assert parsed.engine_version.startswith("openflow-ai-")
    assert parsed.image["page"]["method"] in {"quad", "contour"}
