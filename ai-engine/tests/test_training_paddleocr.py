from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from pipeline.handwriting_onnx import OnnxVocabulary
from training.finetune_paddleocr import (
    LabeledLine,
    PaddleScaffoldError,
    build_character_dict,
    build_vocabulary,
    evaluate_recognizer,
    main,
    prepare_scaffold,
    read_label_file,
    verify_onnx,
)


def _write_image(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.full((24, 48), 250, dtype=np.uint8)
    image[4:20, 8:36] = 20
    success, encoded = cv2.imencode(".png", image)
    assert success
    path.write_bytes(encoded.tobytes())


def _dataset(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "dataset"
    _write_image(root / "crops" / "a.png")
    _write_image(root / "crops" / "b.png")
    train = root / "train.txt"
    train.write_text(
        "crops/a.png\tAb a\ncrops/b.png\tba!\n", encoding="utf-8"
    )
    val = root / "val.txt"
    val.write_text("crops/a.png\tba\n", encoding="utf-8")
    return train, val


def test_character_dictionary_excludes_space_and_builds_paddle_vocabulary() -> None:
    lines = [
        LabeledLine(Path("a.png"), "Ab a"),
        LabeledLine(Path("b.png"), "ba!"),
    ]
    characters = build_character_dict(lines)
    assert characters == ["!", "A", "a", "b"]
    vocabulary = build_vocabulary(characters)
    assert vocabulary == ["", "!", "A", "a", "b", " "]
    with pytest.raises(PaddleScaffoldError):
        build_character_dict([LabeledLine(Path("c.png"), "   ")])
    with pytest.raises(PaddleScaffoldError):
        build_vocabulary([])


def test_read_label_file_resolves_relative_images(tmp_path: Path) -> None:
    train, _ = _dataset(tmp_path)
    lines = read_label_file(train)
    assert len(lines) == 2
    assert lines[0].image == train.parent / "crops" / "a.png"
    assert lines[0].label == "Ab a"
    with pytest.raises(FileNotFoundError):
        read_label_file(tmp_path / "missing.txt")


def test_prepare_scaffold_writes_dict_labels_sidecar_and_scripts(tmp_path: Path) -> None:
    paddle = tmp_path / "PaddleOCR"
    paddle.mkdir()
    train, val = _dataset(tmp_path)
    output_dir = tmp_path / "work"
    onnx_output = tmp_path / "models" / "paddleocr_en.onnx"
    plan = prepare_scaffold(
        paddleocr_root=paddle,
        train_labels=train,
        val_labels=val,
        output_dir=output_dir,
        pretrained_model="/content/models/en_best",
        epochs=12,
        batch_size=8,
        workers=1,
        eval_every=250,
        max_width=512,
        onnx_output=onnx_output,
        use_gpu=True,
    )

    assert plan["train_samples"] == 2
    assert plan["val_samples"] == 1
    assert plan["vocabulary_size"] == 6
    ppocr_dict = output_dir / "ppocr_dict.txt"
    assert ppocr_dict.read_text(encoding="utf-8") == "!\nA\na\nb\n"
    train_rows = (output_dir / "train_list.txt").read_text(encoding="utf-8").splitlines()
    assert len(train_rows) == 2
    image_part, label_part = train_rows[0].split("\t")
    assert label_part == "Ab a"
    assert Path(image_part).resolve() == (train.parent / "crops" / "a.png").resolve()

    sidecar = onnx_output.with_name(onnx_output.name + ".vocab.json")
    assert sidecar.is_file()
    vocabulary = OnnxVocabulary.load(sidecar)
    assert vocabulary.vocabulary == ["", "!", "A", "a", "b", " "]
    assert vocabulary.height == 48
    assert vocabulary.channels == 3
    assert vocabulary.preprocess == "paddleocr"
    assert vocabulary.output == "auto"
    assert vocabulary.max_width == 512

    train_script = (output_dir / "finetune.sh").read_text(encoding="utf-8")
    assert "python tools/train.py -c configs/rec/PP-OCRv3/en_PP-OCRv3_rec.yml" in train_script
    assert "Global.epoch_num=12" in train_script
    assert "Global.pretrained_model=/content/models/en_best" in train_script
    assert "Global.use_space_char=True" in train_script
    assert "Train.dataset.label_file_list=" in train_script
    assert "Global.eval_batch_step=[0,250]" in train_script

    export_script = (output_dir / "export_onnx.sh").read_text(encoding="utf-8")
    assert "python tools/export_model.py" in export_script
    assert "paddle2onnx" in export_script
    assert "--input_shape_dict" in export_script
    assert "Global.save_inference_dir=" in export_script
    assert "best_accuracy" in export_script
    assert onnx_output.name in export_script

    saved_plan = json.loads((output_dir / "paddleocr_plan.json").read_text(encoding="utf-8"))
    assert saved_plan == plan
    assert "Ab a" not in json.dumps(saved_plan)


def test_prepare_scaffold_resume_and_validation_errors(tmp_path: Path) -> None:
    paddle = tmp_path / "PaddleOCR"
    paddle.mkdir()
    train, val = _dataset(tmp_path)
    output_dir = tmp_path / "work"
    plan = prepare_scaffold(
        paddleocr_root=paddle,
        train_labels=train,
        val_labels=val,
        output_dir=output_dir,
        resume="/content/checkpoints/best_accuracy",
        scratch=False,
        onnx_output=tmp_path / "model.onnx",
        output_mode="probabilities",
    )
    assert plan["resume"] == "/content/checkpoints/best_accuracy"
    train_script = (output_dir / "finetune.sh").read_text(encoding="utf-8")
    assert "Global.checkpoints=/content/checkpoints/best_accuracy" in train_script
    assert "Global.pretrained_model" not in train_script
    assert OnnxVocabulary.load(tmp_path / "model.onnx.vocab.json").output == "probabilities"

    with pytest.raises(PaddleScaffoldError, match="PaddleOCR checkout"):
        prepare_scaffold(
            paddleocr_root=tmp_path / "missing",
            train_labels=train,
            val_labels=val,
            output_dir=output_dir,
            scratch=True,
        )
    with pytest.raises(PaddleScaffoldError, match="pretrained-model"):
        prepare_scaffold(
            paddleocr_root=paddle,
            train_labels=train,
            val_labels=val,
            output_dir=output_dir,
        )
    with pytest.raises(PaddleScaffoldError, match="either"):
        prepare_scaffold(
            paddleocr_root=paddle,
            train_labels=train,
            val_labels=val,
            output_dir=output_dir,
            pretrained_model="/content/en_best",
            resume="/content/ckpt",
        )
    with pytest.raises(PaddleScaffoldError, match="epochs"):
        prepare_scaffold(
            paddleocr_root=paddle,
            train_labels=train,
            val_labels=val,
            output_dir=output_dir,
            scratch=True,
            epochs=0,
        )
    unseen = train.parent / "unseen.txt"
    unseen.write_text("crops/a.png\tZ\n", encoding="utf-8")
    with pytest.raises(PaddleScaffoldError, match="missing from the training"):
        prepare_scaffold(
            paddleocr_root=paddle,
            train_labels=train,
            val_labels=unseen,
            output_dir=output_dir,
            scratch=True,
        )
    missing_image = train.parent / "missing.txt"
    missing_image.write_text("crops/missing.png\tAb\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="training image"):
        prepare_scaffold(
            paddleocr_root=paddle,
            train_labels=missing_image,
            val_labels=val,
            output_dir=output_dir,
            scratch=True,
        )


def test_evaluate_recognizer_reports_cer_exact_and_limit(tmp_path: Path) -> None:
    train, _ = _dataset(tmp_path)
    lines = read_label_file(train)

    class FakeRecognizer:
        def recognize_line(self, gray: np.ndarray) -> SimpleNamespace:
            assert gray.shape == (24, 48)
            return SimpleNamespace(text="Ab a")

    result = evaluate_recognizer(FakeRecognizer(), lines, limit=1)
    assert result == {"cer": 0.0, "exact": 1.0, "samples": 1}
    result = evaluate_recognizer(FakeRecognizer(), lines)
    assert result["samples"] == 2
    assert result["exact"] == 0.5
    assert result["cer"] is not None and result["cer"] > 0.0
    with pytest.raises(PaddleScaffoldError):
        evaluate_recognizer(FakeRecognizer(), lines, limit=-1)


def test_verify_onnx_uses_runtime_recognizer_and_cli_prepare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    train, val = _dataset(tmp_path)

    class FakeRecognizer:
        version = "paddleocr-en-rec-v1"

        def __init__(self, onnx_path: Path, vocabulary_path: Path) -> None:
            assert onnx_path == tmp_path / "model.onnx"
            assert vocabulary_path == tmp_path / "model.onnx.vocab.json"
            self.vocabulary = ["", "A", "a", "b", " "]

        def recognize_line(self, gray: np.ndarray) -> SimpleNamespace:
            del gray
            return SimpleNamespace(text="ba")

    monkeypatch.setattr(
        "pipeline.handwriting_onnx.OnnxHandwritingRecognizer", FakeRecognizer
    )
    report = verify_onnx(
        tmp_path / "model.onnx", tmp_path / "model.onnx.vocab.json", val, limit=10
    )
    assert report["samples"] == 1
    assert report["cer"] == 0.0
    assert report["exact"] == 1.0
    assert report["version"] == "paddleocr-en-rec-v1"
    assert report["classes"] == 5

    paddle = tmp_path / "PaddleOCR"
    paddle.mkdir()
    output_dir = tmp_path / "work"
    assert (
        main(
            [
                "prepare",
                "--paddleocr-root",
                str(paddle),
                "--train-labels",
                str(train),
                "--val-labels",
                str(val),
                "--output-dir",
                str(output_dir),
                "--scratch",
                "--epochs",
                "2",
                "--cpu",
            ]
        )
        == 0
    )
    assert (output_dir / "paddleocr_plan.json").is_file()
    assert "vocabulary_size" in capsys.readouterr().out
    assert (
        main(
            [
                "prepare",
                "--paddleocr-root",
                str(tmp_path / "missing"),
                "--train-labels",
                str(train),
                "--val-labels",
                str(val),
                "--output-dir",
                str(output_dir),
                "--scratch",
            ]
        )
        == 2
    )
    assert "error:" in capsys.readouterr().err
