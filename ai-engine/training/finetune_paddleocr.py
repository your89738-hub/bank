"""Scaffold PaddleOCR English fine-tuning and ONNX export (offline, D51/D54).

PaddleOCR's pretrained English recognizer is the recommended next step after the
from-scratch CTC baseline. This script does **not** import or install PaddlePaddle; it
prepares everything the official PaddleOCR commands need, writes the runtime vocabulary
sidecar for the 48px/3-channel ONNX profile, and can verify an exported ONNX model with
the runtime recognizer:

    python training/finetune_paddleocr.py prepare \
        --paddleocr-root /content/PaddleOCR \
        --train-labels /content/handwriting/rec_gt_train.txt \
        --val-labels /content/handwriting/rec_gt_val.txt \
        --output-dir /content/paddleocr \
        --pretrained-model /content/models/en_PP-OCRv3_rec_train/best_accuracy

    bash /content/paddleocr/finetune.sh
    bash /content/paddleocr/export_onnx.sh
    python training/finetune_paddleocr.py verify \
        --onnx /content/paddleocr/paddleocr_en.onnx \
        --vocabulary /content/paddleocr/paddleocr_en.onnx.vocab.json \
        --val-labels /content/handwriting/rec_gt_val.txt --limit 200

Run `prepare` in Colab/offline workspace; datasets and checkpoints contain customer
text and must stay outside the repository. The scaffold itself only writes the character
set, paths, shell scripts and the vocabulary sidecar.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.handwriting_onnx import PADDLE_HEIGHT, save_vocabulary
from training.metrics import aggregate_character_error_rate, exact_match_accuracy

DEFAULT_BASE_CONFIG = "configs/rec/PP-OCRv3/en_PP-OCRv3_rec.yml"
DEFAULT_VERSION = "paddleocr-en-rec-v1"
DEFAULT_MAX_WIDTH = 640
DEFAULT_INPUT_SHAPE_DICT = "{'x': [1, 3, 48, -1]}"
PADDLE_CHANNELS = 3


class PaddleScaffoldError(ValueError):
    """The scaffold inputs or generated plan are invalid."""


@dataclass(frozen=True)
class LabeledLine:
    image: Path
    label: str


def read_label_file(path: str | Path, root: Path | None = None) -> list[LabeledLine]:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"label file not found: {source}")
    base = root or source.parent
    lines: list[LabeledLine] = []
    for line_number, raw in enumerate(
        source.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not raw.strip():
            continue
        parts = raw.split("\t")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            raise PaddleScaffoldError(
                f"{source.name} line {line_number}: expected image<TAB>label"
            )
        image = Path(parts[0])
        if not image.is_absolute():
            image = base / image
        lines.append(LabeledLine(image=image, label=parts[1]))
    return lines


def build_character_dict(lines: Iterable[LabeledLine]) -> list[str]:
    """Sorted unique characters from the labels, excluding the space token."""
    characters: set[str] = set()
    for line in lines:
        for character in line.label:
            if character == " ":
                continue
            if character in {"\t", "\n", "\r"}:
                raise PaddleScaffoldError("label contains a control character")
            characters.add(character)
    if not characters:
        raise PaddleScaffoldError("character dictionary is empty")
    return sorted(characters)


def build_vocabulary(characters: Sequence[str]) -> list[str]:
    """CTC vocabulary matching PaddleOCR ``CTCLabelDecode`` with `use_space_char`."""
    if not characters:
        raise PaddleScaffoldError("character dictionary is empty")
    vocabulary = ["", *characters]
    if " " not in vocabulary:
        vocabulary.append(" ")
    if len(vocabulary) != len(set(vocabulary)):
        raise PaddleScaffoldError("character dictionary contains duplicate entries")
    return vocabulary


def write_character_dict(path: Path, characters: Sequence[str]) -> None:
    if any(character in {" ", "\t", "\n", "\r"} for character in characters):
        raise PaddleScaffoldError("character dictionary must not contain whitespace")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(characters) + "\n", encoding="utf-8")


def write_label_list(path: Path, lines: Sequence[LabeledLine]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        f"{line.image.resolve().as_posix()}\t{line.label}" for line in lines
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def _shell_override(key: str, value: Any) -> str:
    return shlex.quote(f"{key}={value}")


def _join_commands(commands: Sequence[str]) -> str:
    return " \\\n    ".join(commands)


def build_train_script(
    *,
    paddleocr_root: Path,
    base_config: str,
    character_dict: Path,
    train_list: Path,
    val_list: Path,
    dataset_dir: Path,
    checkpoints_dir: Path,
    pretrained_model: str | None,
    resume: str | None,
    epochs: int,
    batch_size: int,
    workers: int,
    eval_every: int,
    max_text_length: int,
    use_gpu: bool,
) -> str:
    overrides = [
        _shell_override("Global.character_dict_path", str(character_dict)),
        "Global.use_space_char=True",
        _shell_override("Global.save_model_dir", str(checkpoints_dir)),
        _shell_override("Global.epoch_num", epochs),
        _shell_override("Global.max_text_length", max_text_length),
        "Global.print_batch_step=20",
        _shell_override("Global.eval_batch_step", f"[0,{eval_every}]"),
        _shell_override("Global.use_gpu", use_gpu),
        _shell_override("Train.dataset.data_dir", str(dataset_dir)),
        _shell_override(
            "Train.dataset.label_file_list", f"[{train_list.as_posix()}]"
        ),
        _shell_override("Eval.dataset.data_dir", str(dataset_dir)),
        _shell_override(
            "Eval.dataset.label_file_list", f"[{val_list.as_posix()}]"
        ),
        _shell_override("Train.loader.batch_size_per_card", batch_size),
        _shell_override("Eval.loader.batch_size_per_card", batch_size),
        _shell_override("Train.loader.num_workers", workers),
        _shell_override("Eval.loader.num_workers", workers),
    ]
    if resume:
        overrides.append(_shell_override("Global.checkpoints", resume))
    elif pretrained_model:
        overrides.append(
            _shell_override("Global.pretrained_model", pretrained_model)
        )
    return "\n".join(
        [
            "#!/usr/bin/env bash",
            "set -euo pipefail",
            f"cd {shlex.quote(str(paddleocr_root))}",
            "",
            f"python tools/train.py -c {shlex.quote(base_config)} \\",
            f"    -o {_join_commands(overrides)}",
            "",
        ]
    )


def build_export_script(
    *,
    paddleocr_root: Path,
    base_config: str,
    character_dict: Path,
    checkpoints_dir: Path,
    inference_dir: Path,
    onnx_output: Path,
    max_text_length: int,
    input_shape_dict: str,
) -> str:
    export_overrides = [
        _shell_override(
            "Global.pretrained_model", str(checkpoints_dir / "best_accuracy")
        ),
        _shell_override("Global.save_inference_dir", str(inference_dir)),
        _shell_override("Global.character_dict_path", str(character_dict)),
        "Global.use_space_char=True",
        _shell_override("Global.max_text_length", max_text_length),
        "Global.use_gpu=False",
    ]
    paddle2onnx_commands = [
        "paddle2onnx",
        _shell_override("--model_dir", str(inference_dir)),
        _shell_override("--model_filename", "inference.pdmodel"),
        _shell_override("--params_filename", "inference.pdiparams"),
        _shell_override("--save_file", str(onnx_output)),
        "--opset_version 11",
        "--enable_onnx_checker True",
        _shell_override("--input_shape_dict", input_shape_dict),
    ]
    return "\n".join(
        [
            "#!/usr/bin/env bash",
            "set -euo pipefail",
            f"cd {shlex.quote(str(paddleocr_root))}",
            "",
            f"python tools/export_model.py -c {shlex.quote(base_config)} \\",
            f"    -o {_join_commands(export_overrides)}",
            "",
            " \\\n    ".join(paddle2onnx_commands),
            "",
        ]
    )


def _write_script(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    try:
        path.chmod(0o755)
    except OSError:
        pass


def prepare_scaffold(
    *,
    paddleocr_root: Path,
    train_labels: Path,
    val_labels: Path,
    output_dir: Path,
    pretrained_model: str | None = None,
    resume: str | None = None,
    scratch: bool = False,
    base_config: str = DEFAULT_BASE_CONFIG,
    version: str = DEFAULT_VERSION,
    epochs: int = 20,
    batch_size: int = 16,
    workers: int = 2,
    eval_every: int = 1000,
    max_width: int = DEFAULT_MAX_WIDTH,
    max_text_length: int = 64,
    onnx_output: Path | None = None,
    output_mode: str = "auto",
    input_shape_dict: str = DEFAULT_INPUT_SHAPE_DICT,
    use_gpu: bool = True,
) -> dict[str, Any]:
    if not paddleocr_root.is_dir():
        raise PaddleScaffoldError(f"PaddleOCR checkout not found: {paddleocr_root}")
    if pretrained_model and resume:
        raise PaddleScaffoldError("pass either --pretrained-model or --resume, not both")
    if not scratch and not pretrained_model and not resume:
        raise PaddleScaffoldError(
            "--pretrained-model or --resume is required (or pass --scratch)"
        )
    if epochs < 1:
        raise PaddleScaffoldError("--epochs must be positive")
    if batch_size < 1:
        raise PaddleScaffoldError("--batch-size must be positive")
    if workers < 0:
        raise PaddleScaffoldError("--workers must be zero or positive")
    if eval_every < 1:
        raise PaddleScaffoldError("--eval-every must be positive")
    if max_width < PADDLE_HEIGHT:
        raise PaddleScaffoldError("--max-width must be at least 48")
    if max_text_length < 1:
        raise PaddleScaffoldError("--max-text-length must be positive")
    if output_mode not in {"logits", "probabilities", "auto"}:
        raise PaddleScaffoldError(
            "--output-mode must be logits, probabilities or auto"
        )
    train_lines = read_label_file(train_labels)
    val_lines = read_label_file(val_labels)
    if not train_lines or not val_lines:
        raise PaddleScaffoldError("train and validation label files must be non-empty")
    for line in [*train_lines, *val_lines]:
        if not line.image.is_file():
            raise FileNotFoundError(f"training image not found: {line.image}")
    characters = build_character_dict(train_lines)
    character_set = set(characters) | {" "}
    unseen = sorted(
        {character for line in val_lines for character in line.label}
        - character_set
    )
    if unseen:
        raise PaddleScaffoldError(
            "validation labels contain characters missing from the training "
            f"dictionary: {''.join(unseen)}"
        )
    vocabulary = build_vocabulary(characters)
    output_dir.mkdir(parents=True, exist_ok=True)
    character_dict = output_dir / "ppocr_dict.txt"
    train_list = output_dir / "train_list.txt"
    val_list = output_dir / "val_list.txt"
    train_script = output_dir / "finetune.sh"
    export_script = output_dir / "export_onnx.sh"
    checkpoints_dir = output_dir / "checkpoints"
    inference_dir = output_dir / "inference"
    target_onnx = onnx_output or (output_dir / "paddleocr_en.onnx")
    sidecar = target_onnx.with_name(target_onnx.name + ".vocab.json")
    write_character_dict(character_dict, characters)
    write_label_list(train_list, train_lines)
    write_label_list(val_list, val_lines)
    save_vocabulary(
        sidecar,
        vocabulary,
        version=version,
        height=PADDLE_HEIGHT,
        max_width=max_width,
        channels=PADDLE_CHANNELS,
        preprocess="paddleocr",
        output=output_mode,
    )
    _write_script(
        train_script,
        build_train_script(
            paddleocr_root=paddleocr_root,
            base_config=base_config,
            character_dict=character_dict,
            train_list=train_list,
            val_list=val_list,
            dataset_dir=output_dir,
            checkpoints_dir=checkpoints_dir,
            pretrained_model=pretrained_model,
            resume=resume,
            epochs=epochs,
            batch_size=batch_size,
            workers=workers,
            eval_every=eval_every,
            max_text_length=max_text_length,
            use_gpu=use_gpu,
        ),
    )
    _write_script(
        export_script,
        build_export_script(
            paddleocr_root=paddleocr_root,
            base_config=base_config,
            character_dict=character_dict,
            checkpoints_dir=checkpoints_dir,
            inference_dir=inference_dir,
            onnx_output=target_onnx,
            max_text_length=max_text_length,
            input_shape_dict=input_shape_dict,
        ),
    )
    plan = {
        "version": version,
        "paddleocr_root": str(paddleocr_root),
        "base_config": base_config,
        "pretrained_model": pretrained_model,
        "resume": resume,
        "scratch": scratch,
        "epochs": epochs,
        "batch_size": batch_size,
        "workers": workers,
        "eval_every": eval_every,
        "max_width": max_width,
        "max_text_length": max_text_length,
        "use_gpu": use_gpu,
        "train_samples": len(train_lines),
        "val_samples": len(val_lines),
        "vocabulary_size": len(vocabulary),
        "character_dict": str(character_dict),
        "train_list": str(train_list),
        "val_list": str(val_list),
        "checkpoints_dir": str(checkpoints_dir),
        "train_script": str(train_script),
        "export_script": str(export_script),
        "onnx_output": str(target_onnx),
        "vocabulary_file": str(sidecar),
        "output_mode": output_mode,
        "input_shape_dict": input_shape_dict,
    }
    (output_dir / "paddleocr_plan.json").write_text(
        json.dumps(plan, indent=2) + "\n", encoding="utf-8"
    )
    return plan


def evaluate_recognizer(
    recognizer: Any,
    lines: Sequence[LabeledLine],
    *,
    limit: int = 0,
) -> dict[str, Any]:
    """Measure CER/exact on validation lines using any ``recognize_line`` object."""
    if limit < 0:
        raise PaddleScaffoldError("--limit must be zero or positive")
    pairs: list[tuple[str, str]] = []
    for line in lines:
        if limit and len(pairs) >= limit:
            break
        data = np.fromfile(str(line.image), dtype=np.uint8)
        gray = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        if gray is None or gray.size == 0:
            continue
        reading = recognizer.recognize_line(gray)
        text = reading.text if hasattr(reading, "text") else str(reading)
        pairs.append((line.label, text))
    return {
        "cer": aggregate_character_error_rate(pairs),
        "exact": exact_match_accuracy(pairs),
        "samples": len(pairs),
    }


def verify_onnx(
    onnx_path: Path,
    vocabulary_path: Path,
    val_labels: Path,
    *,
    limit: int = 200,
) -> dict[str, Any]:
    from pipeline.handwriting_onnx import OnnxHandwritingRecognizer

    recognizer = OnnxHandwritingRecognizer(onnx_path, vocabulary_path)
    lines = read_label_file(val_labels)
    result = evaluate_recognizer(recognizer, lines, limit=limit)
    result["version"] = recognizer.version
    result["classes"] = len(recognizer.vocabulary)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare = subparsers.add_parser(
        "prepare", help="write dict, label lists, sidecar and runnable scripts"
    )
    prepare.add_argument("--paddleocr-root", type=Path, required=True)
    prepare.add_argument("--train-labels", type=Path, required=True)
    prepare.add_argument("--val-labels", type=Path, required=True)
    prepare.add_argument("--output-dir", type=Path, required=True)
    prepare.add_argument("--pretrained-model", default=None)
    prepare.add_argument("--resume", default=None)
    prepare.add_argument("--scratch", action="store_true")
    prepare.add_argument("--base-config", default=DEFAULT_BASE_CONFIG)
    prepare.add_argument("--version", default=DEFAULT_VERSION)
    prepare.add_argument("--epochs", type=int, default=20)
    prepare.add_argument("--batch-size", type=int, default=16)
    prepare.add_argument("--workers", type=int, default=2)
    prepare.add_argument("--eval-every", type=int, default=1000)
    prepare.add_argument("--max-width", type=int, default=DEFAULT_MAX_WIDTH)
    prepare.add_argument("--max-text-length", type=int, default=64)
    prepare.add_argument("--onnx-output", type=Path, default=None)
    prepare.add_argument(
        "--output-mode", choices=("auto", "logits", "probabilities"), default="auto"
    )
    prepare.add_argument("--input-shape-dict", default=DEFAULT_INPUT_SHAPE_DICT)
    prepare.add_argument("--cpu", action="store_true")
    verify = subparsers.add_parser(
        "verify", help="run an exported ONNX model on validation lines"
    )
    verify.add_argument("--onnx", type=Path, required=True)
    verify.add_argument("--vocabulary", type=Path, required=True)
    verify.add_argument("--val-labels", type=Path, required=True)
    verify.add_argument("--limit", type=int, default=200)
    verify.add_argument("--report", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "prepare":
            plan = prepare_scaffold(
                paddleocr_root=args.paddleocr_root,
                train_labels=args.train_labels,
                val_labels=args.val_labels,
                output_dir=args.output_dir,
                pretrained_model=args.pretrained_model,
                resume=args.resume,
                scratch=args.scratch,
                base_config=args.base_config,
                version=args.version,
                epochs=args.epochs,
                batch_size=args.batch_size,
                workers=args.workers,
                eval_every=args.eval_every,
                max_width=args.max_width,
                max_text_length=args.max_text_length,
                onnx_output=args.onnx_output,
                output_mode=args.output_mode,
                input_shape_dict=args.input_shape_dict,
                use_gpu=not args.cpu,
            )
            print(json.dumps(plan, indent=2))
            return 0
        report = verify_onnx(
            args.onnx,
            args.vocabulary,
            args.val_labels,
            limit=args.limit,
        )
        payload = json.dumps(report, indent=2)
        print(payload)
        if args.report is not None:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(payload + "\n", encoding="utf-8")
        return 0
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
