"""Readiness endpoints. The database is stubbed so the tests never touch Atlas."""

from fastapi.testclient import TestClient

from app import main
from app.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_db_reports_ok_when_atlas_answers(monkeypatch) -> None:
    async def fake_ping() -> bool:
        return True

    monkeypatch.setattr(main, "ping", fake_ping)

    response = client.get("/health/db")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_db_reports_unavailable_without_leaking_details(monkeypatch) -> None:
    async def failing_ping() -> bool:
        raise RuntimeError("mongodb://user:secret@host")  # never echoed back

    monkeypatch.setattr(main, "ping", failing_ping)

    response = client.get("/health/db")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert "secret" not in response.text
    assert "mongodb" not in response.text
    assert "RuntimeError" not in response.text


def test_health_ai_reports_active_english_onnx_model() -> None:
    response = client.get("/health/ai")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["engine_version"] == "openflow-ai-0.7.0"
    assert body["handwriting"]["model"] == "english_handwriting_line_v1"
    assert body["handwriting"]["version"] == "paddleocr-en-rec-v1"
    assert body["handwriting"]["format"] == "onnx"
    assert body["handwriting"]["vocabulary_size"] == 838
    assert body["handwriting"]["onnxruntime"] is True


def test_health_ai_hides_failures(monkeypatch) -> None:
    def failing():
        raise RuntimeError("C:/secret/path")

    monkeypatch.setattr(main, "_ai_health", failing)
    response = client.get("/health/ai")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert "secret" not in response.text
