from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from pipeline import model_registry
from pipeline.checkbox import active_calibration, load_calibration
from pipeline.digits import DigitClassifier
from pipeline.handwriting import active_recognizer
from pipeline.model_registry import (
    DEFAULT_REGISTRY_PATH,
    MODEL_KINDS,
    RegistryError,
    active_model_name,
    approve_model,
    load_registry,
    main,
    register_model,
    resolve_active_path,
    rollback_model,
    sha256_file,
    verify_registry,
)

MODELS = Path(__file__).resolve().parent.parent / "models"


def test_default_registry_is_valid_and_wired_into_runtime() -> None:
    assert verify_registry() == []
    registry = load_registry()
    assert set(registry["active"]) == set(MODEL_KINDS)
    assert active_model_name("digit") == "digit_mlp_v1"
    assert resolve_active_path("digit") == MODELS / "digit_mlp_v1.npz"
    assert DigitClassifier().version.startswith("digit-mlp")
    assert active_recognizer().version == "handwriting-line-v1"
    assert active_calibration().version == "checkbox-calibration-v1"
    assert load_calibration(MODELS / "checkbox_calibration_v1.json").ink_threshold == 0.03
    # Text model artifacts must be LF so hashes match Linux checkouts (Render/Docker/CI).
    for name in ("registry.json", "checkbox_calibration_v1.json"):
        assert b"\r\n" not in (MODELS / name).read_bytes(), name


def _temp_registry(tmp_path: Path) -> Path:
    models = tmp_path / "models"
    models.mkdir()
    shutil.copy2(MODELS / "digit_mlp_v1.npz", models / "digit_mlp_v1.npz")
    registry = {
        "schema_version": 1,
        "models": {
            "digit_mlp_v1": {
                "kind": "digit",
                "file": "digit_mlp_v1.npz",
                "version": "digit-mlp-v1",
                "sha256": sha256_file(models / "digit_mlp_v1.npz"),
                "status": "active",
            }
        },
        "active": {"digit": "digit_mlp_v1"},
        "history": [],
    }
    path = models / "registry.json"
    path.write_text(json.dumps(registry), encoding="utf-8")
    return path


def test_register_approve_rollback_and_tamper_detection(tmp_path: Path) -> None:
    registry_path = _temp_registry(tmp_path)
    artifact = tmp_path / "digit_mlp_v2.npz"
    shutil.copy2(MODELS / "digit_mlp_v1.npz", artifact)
    name = register_model(
        "digit",
        artifact,
        name="digit_mlp_v2",
        version="digit-mlp-v2",
        metrics={"holdout_accuracy": 0.91},
        path=registry_path,
    )
    assert name == "digit_mlp_v2"
    registry = load_registry(registry_path)
    assert registry["models"]["digit_mlp_v2"]["status"] == "candidate"
    with pytest.raises(RegistryError):
        register_model("digit", artifact, name="digit_mlp_v2", path=registry_path)

    approve_model("digit_mlp_v2", path=registry_path)
    registry = load_registry(registry_path)
    assert registry["active"]["digit"] == "digit_mlp_v2"
    assert registry["models"]["digit_mlp_v1"]["status"] == "archived"
    assert resolve_active_path("digit", registry_path).name == "digit_mlp_v2.npz"
    assert rollback_model("digit", registry_path) == "digit_mlp_v1"
    assert load_registry(registry_path)["active"]["digit"] == "digit_mlp_v1"

    approve_model("digit_mlp_v2", path=registry_path)
    (tmp_path / "models" / "digit_mlp_v2.npz").write_bytes(b"tampered")
    registry_path.write_text(
        json.dumps(
            {
                **load_registry(registry_path),
                "active": {"digit": "digit_mlp_v2"},
            }
        ),
        encoding="utf-8",
    )
    errors = verify_registry(registry_path)
    assert any("digit_mlp_v2" in error and "sha256" in error for error in errors)
    with pytest.raises(RegistryError):
        resolve_active_path("digit", registry_path)


def test_registry_rejects_bad_shapes_and_missing_previous(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(RegistryError):
        load_registry(bad)
    bad.write_text(
        json.dumps({"schema_version": 1, "models": {}, "active": {}, "history": []}),
        encoding="utf-8",
    )
    with pytest.raises(RegistryError):
        rollback_model("digit", bad)
    with pytest.raises(RegistryError):
        resolve_active_path("digit", bad)
    with pytest.raises(RegistryError):
        active_model_name("unknown", bad)
    with pytest.raises(RegistryError):
        approve_model("missing", bad)
    with pytest.raises(RegistryError):
        register_model("digit", tmp_path / "missing.npz", path=bad)
    assert verify_registry(bad)


def test_registry_cli_list_verify_errors(tmp_path: Path, capsys) -> None:
    assert main(["list"]) == 0
    assert "digit_mlp_v1" in capsys.readouterr().out
    assert main(["verify"]) == 0
    assert "verified" in capsys.readouterr().out
    missing = tmp_path / "missing.json"
    assert main(["--registry", str(missing), "verify"]) == 1
    assert "error:" in capsys.readouterr().err
    assert main(["approve", "missing"]) == 2
    assert "error:" in capsys.readouterr().err


def test_active_model_env_override(tmp_path: Path, monkeypatch) -> None:
    registry_path = _temp_registry(tmp_path)
    monkeypatch.setenv("OPENFLOW_MODEL_REGISTRY", str(registry_path))
    assert model_registry.registry_path() == registry_path
    assert resolve_active_path("digit").name == "digit_mlp_v1.npz"
    assert DEFAULT_REGISTRY_PATH.is_file()
