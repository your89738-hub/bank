"""ONNX runtime packaging and handwriting smoke-test script checks (D57)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def test_both_dockerfiles_install_the_onnx_runtime_requirements() -> None:
    requirements = (ROOT / "ai-engine" / "requirements-onnx.txt").read_text(encoding="utf-8")
    assert "onnxruntime>=1.19" in requirements
    for relative in ("Dockerfile", "backend/Dockerfile"):
        dockerfile = (ROOT / relative).read_text(encoding="utf-8")
        assert "COPY ai-engine/requirements-onnx.txt" in dockerfile
        assert "requirements-onnx.txt" in dockerfile
        assert "onnx" in dockerfile.lower()
        assert dockerfile.index("COPY ai-engine/requirements-onnx.txt") < dockerfile.index(
            "pip install --no-cache-dir -r /app/ai-engine/requirements-onnx.txt"
        )
        assert "COPY scripts/smoke-handwriting.py /app/scripts/smoke-handwriting.py" in dockerfile


def test_smoke_script_runs_with_injected_recognizer(
    monkeypatch, capsys
) -> None:
    script_path = ROOT / "scripts" / "smoke-handwriting.py"
    spec = importlib.util.spec_from_file_location("smoke_handwriting", script_path)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    line = module.synthetic_line()
    assert line.shape == (48, 192)
    assert (line < 128).sum() > 100

    class FakeRecognizer:
        version = "test-v1"

        def __init__(self) -> None:
            self.vocabulary = ["", "A", " "]

        def recognize_line(self, image: np.ndarray) -> SimpleNamespace:
            assert image.shape == (48, 192)
            return SimpleNamespace(
                text="Test", confidence=0.9, windows=4, ink_pixels=250
            )

    monkeypatch.setattr(module, "build_recognizer", lambda model, vocab: FakeRecognizer())
    assert module.main([]) == 0
    output = capsys.readouterr().out
    assert '"version": "test-v1"' in output
    assert '"vocabulary_size": 3' in output

    def broken(model, vocab):
        raise RuntimeError("secret model path")

    monkeypatch.setattr(module, "build_recognizer", broken)
    assert module.main([]) == 2
    error = capsys.readouterr().err
    assert "secret" not in error
    assert "handwriting smoke test failed" in error
