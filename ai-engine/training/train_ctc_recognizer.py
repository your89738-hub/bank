"""Train a compact CTC handwriting line recognizer on a GPU (D18/D51, offline only).

This is an offline training tool, never imported by the runtime engine. Input is the
output of `prepare_recognition_dataset.py` (`rec_gt_train.txt` / `rec_gt_val.txt` with
`image<TAB>label` lines and `my_dict.txt`). It trains a small CNN + BiLSTM + CTC model
that a T4 Colab GPU handles easily, reports corpus CER, and saves a versioned checkpoint
(optionally ONNX for CPU inference later).

Improvements over the starter trainer: dropout, stronger online augmentation, a larger
BiLSTM default (192), warm-up + cosine learning-rate decay, early stopping and resume,
and final validation with CTC prefix beam search.

Real labels are customer data: keep checkpoints and datasets outside the repository
unless the model has been approved through the D50/D51 registry process.

Usage (from `ai-engine/`):

    python training/train_ctc_recognizer.py \\
        --train-labels D:\\temp\\hw\\rec_gt_train.txt \\
        --val-labels D:\\temp\\hw\\rec_gt_val.txt \\
        --dict D:\\temp\\hw\\my_dict.txt \\
        --output D:\\temp\\hw\\handwriting_ctc.pt --epochs 40
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, Dataset

# `python training/train_ctc_recognizer.py` puts training/ on sys.path, not the
# ai-engine root, so add the root before importing the training package.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from training.ctc_decode import beam_search_decode
from training.metrics import aggregate_character_error_rate
from training.schedule import learning_rate_for_epoch

SPACE = " "
BLANK_INDEX = 0
VERSION = "handwriting-ctc-v1"
IMAGE_HEIGHT = 32
MAX_IMAGE_WIDTH = 1024
DEFAULT_MAX_WIDTH = 512


@dataclass(frozen=True)
class Sample:
    path: Path
    label: str


def read_label_file(path: str | Path, root: Path | None = None) -> list[Sample]:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"label file not found: {source}")
    base = root or source.parent
    samples: list[Sample] = []
    for line_number, line in enumerate(
        source.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            raise ValueError(f"{source.name} line {line_number}: expected image<TAB>label")
        image = Path(parts[0])
        if not image.is_absolute():
            image = base / image
        samples.append(Sample(path=image, label=parts[1]))
    return samples


def read_dictionary(path: str | Path) -> list[str]:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"dictionary not found: {source}")
    characters = [line for line in source.read_text(encoding="utf-8").splitlines() if line]
    if not characters:
        raise ValueError("dictionary is empty")
    # CTC blank is index 0; keep a space token last when it is not in the dict.
    vocabulary = [""] + characters
    if SPACE not in vocabulary:
        vocabulary.append(SPACE)
    if len(vocabulary) != len(set(vocabulary)):
        raise ValueError("dictionary contains duplicate characters")
    return vocabulary


def encode_label(label: str, vocabulary: list[str]) -> list[int]:
    index = {character: position for position, character in enumerate(vocabulary)}
    try:
        return [index[character] for character in label]
    except KeyError as exc:
        raise ValueError(f"label contains a character outside the dictionary: {exc}") from exc


def decode_indices(indices: list[int], vocabulary: list[str]) -> str:
    """Greedy CTC decode: collapse repeats, then drop blanks."""
    output: list[str] = []
    previous = -1
    for index in indices:
        if index != previous and index != BLANK_INDEX:
            output.append(vocabulary[index] if index < len(vocabulary) else "")
        previous = index
    return "".join(output)


class LineDataset(Dataset):
    def __init__(
        self,
        samples: list[Sample],
        vocabulary: list[str],
        *,
        height: int = IMAGE_HEIGHT,
        max_width: int = MAX_IMAGE_WIDTH,
        augment: bool = False,
        seed: int = 0,
    ) -> None:
        self.samples = samples
        self.vocabulary = vocabulary
        self.height = height
        self.max_width = max_width
        self.augment = augment
        self.rng = np.random.default_rng(seed)

    def __len__(self) -> int:
        return len(self.samples)

    def _load(self, path: Path) -> np.ndarray:
        data = np.fromfile(str(path), dtype=np.uint8)
        gray = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        if gray is None or gray.size == 0:
            raise ValueError(f"cannot decode image: {path.name}")
        return gray

    def _resize(self, gray: np.ndarray) -> np.ndarray:
        height, width = gray.shape
        scale = self.height / max(1, height)
        new_width = max(1, min(self.max_width, round(width * scale)))
        return cv2.resize(
            gray, (new_width, self.height), interpolation=cv2.INTER_AREA
        ).astype(np.float32)

    def _augment(self, image: np.ndarray) -> np.ndarray:
        height, width = image.shape
        angle = float(self.rng.uniform(-4.0, 4.0))
        scale = float(self.rng.uniform(0.88, 1.12))
        shear = float(self.rng.uniform(-0.15, 0.15))
        shift_x = float(self.rng.uniform(-0.04, 0.04) * width)
        shift_y = float(self.rng.uniform(-0.06, 0.06) * height)
        center = (width / 2.0, height / 2.0)
        matrix = cv2.getRotationMatrix2D(center, angle, scale)
        # Horizontal shear around the image centre, then translation.
        matrix[0, 1] += shear
        matrix[0, 2] -= shear * center[1]
        matrix[0, 2] += shift_x
        matrix[1, 2] += shift_y
        warped = cv2.warpAffine(
            image,
            matrix,
            (width, height),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        # Stroke thickness: erode dark-on-light thickens ink, dilate thins it.
        if float(self.rng.random()) < 0.25:
            kernel = np.ones((2, 2), np.uint8)
            if float(self.rng.random()) < 0.5:
                warped = cv2.erode(warped, kernel, iterations=1)
            else:
                warped = cv2.dilate(warped, kernel, iterations=1)
        if float(self.rng.random()) < 0.25:
            warped = cv2.GaussianBlur(
                warped, (3, 3), float(self.rng.uniform(0.3, 0.9))
            )
        if float(self.rng.random()) < 0.35:
            contrast = float(self.rng.uniform(0.85, 1.15))
            brightness = float(self.rng.uniform(-18.0, 18.0))
            warped = warped * contrast + brightness
        if float(self.rng.random()) < 0.30:
            sigma = float(self.rng.uniform(2.0, 8.0))
            noise = self.rng.normal(0.0, sigma, warped.shape)
            warped = warped + noise
        return np.clip(warped, 0.0, 255.0).astype(np.float32)

    def __getitem__(self, index: int) -> dict[str, Any]:
        sample = self.samples[index]
        image = self._resize(self._load(sample.path))
        if self.augment and float(self.rng.random()) < 0.8:
            image = self._augment(image)
        # Ink-positive normalisation: dark strokes become high values.
        tensor = torch.from_numpy(((255.0 - image) / 255.0).astype(np.float32)).unsqueeze(0)
        target = torch.tensor(
            encode_label(sample.label, self.vocabulary), dtype=torch.long
        )
        return {
            "image": tensor,
            "width": tensor.shape[2],
            "target": target,
            "label": sample.label,
        }


def _minimum_frames(target: torch.Tensor) -> int:
    """CTC needs one frame per label plus one per repeated neighbour."""
    values = target.tolist()
    repeats = sum(1 for left, right in itertools.pairwise(values) if left == right)
    return max(1, len(values) + repeats)


def collate(batch: list[dict[str, Any]]) -> dict[str, Any]:
    # Four stride-2 pools make the time axis floor(width / 16). Pad short crops so
    # every sample has at least the frames its CTC target needs, and report the exact
    # lengths (ceil() would exceed the real output length and CTC would reject it).
    required = [_minimum_frames(item["target"]) for item in batch]
    widths = [item["width"] for item in batch]
    max_width = max(max(width, 16 * frames) for width, frames in zip(widths, required))
    images = torch.zeros(len(batch), 1, IMAGE_HEIGHT, max_width, dtype=torch.float32)
    for index, item in enumerate(batch):
        images[index, :, :, : item["width"]] = item["image"]
    targets = torch.cat([item["target"] for item in batch])
    input_lengths = torch.tensor(
        [
            max(1, width // 16, frames)
            for width, frames in zip(widths, required)
        ],
        dtype=torch.long,
    )
    target_lengths = torch.tensor(
        [item["target"].shape[0] for item in batch], dtype=torch.long
    )
    return {
        "images": images,
        "targets": targets,
        "input_lengths": input_lengths,
        "target_lengths": target_lengths,
        "labels": [item["label"] for item in batch],
        "widths": [item["width"] for item in batch],
    }


class CRNN(nn.Module):
    def __init__(self, classes: int, hidden: int = 192, dropout: float = 0.2) -> None:
        super().__init__()
        channels = (32, 64, 128, 256)
        layers: list[nn.Module] = []
        previous = 1
        for channel in channels:
            layers.extend(
                [
                    nn.Conv2d(previous, channel, kernel_size=3, padding=1),
                    nn.BatchNorm2d(channel),
                    nn.ReLU(inplace=True),
                    nn.MaxPool2d(2, 2),
                ]
            )
            previous = channel
        self.cnn = nn.Sequential(*layers)
        self.lstm = nn.LSTM(
            previous,
            hidden,
            num_layers=2,
            bidirectional=True,
            batch_first=True,
            dropout=max(0.0, dropout),
        )
        self.dropout = nn.Dropout(dropout)
        self.head = nn.Linear(hidden * 2, classes)

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        features = self.cnn(images)
        # Height is collapsed; width stays the CTC time axis.
        features = features.mean(dim=2)
        sequence = features.permute(0, 2, 1)
        encoded, _ = self.lstm(sequence)
        return self.head(self.dropout(encoded))


def greedy_decode(logits: torch.Tensor, vocabulary: list[str]) -> list[str]:
    indices = logits.argmax(dim=2).detach().cpu().tolist()
    return [decode_indices(row, vocabulary) for row in indices]


def train_epoch(
    model: CRNN,
    loader: DataLoader,
    criterion: nn.CTCLoss,
    optimizer: torch.optim.Optimizer,
    device: torch.device,
    vocabulary: list[str],
    *,
    clip: float = 5.0,
) -> float:
    model.train()
    total_loss = 0.0
    batches = 0
    for batch in loader:
        images = batch["images"].to(device)
        targets = batch["targets"].to(device)
        logits = model(images)
        log_probs = logits.log_softmax(dim=2).permute(1, 0, 2)
        loss = criterion(
            log_probs,
            targets,
            batch["input_lengths"],
            batch["target_lengths"],
        )
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), clip)
        optimizer.step()
        total_loss += float(loss.detach())
        batches += 1
    return total_loss / max(1, batches)


@torch.no_grad()
def validate(
    model: CRNN,
    loader: DataLoader,
    device: torch.device,
    vocabulary: list[str],
    *,
    beam_width: int = 0,
    limit: int = 0,
) -> dict[str, Any]:
    model.eval()
    pairs: list[tuple[str, str]] = []
    for batch in loader:
        logits = model(batch["images"].to(device))
        if beam_width > 1:
            probabilities = logits.softmax(dim=2).detach().cpu().numpy()
            predictions = [
                beam_search_decode(row, vocabulary, beam_width=beam_width)[0]
                for row in probabilities
            ]
        else:
            predictions = greedy_decode(logits, vocabulary)
        for reference, prediction in zip(batch["labels"], predictions, strict=True):
            pairs.append((reference, prediction))
            if limit and len(pairs) >= limit:
                break
        if limit and len(pairs) >= limit:
            break
    return {
        "cer": aggregate_character_error_rate(pairs),
        "exact": (
            round(
                sum(1 for reference, prediction in pairs if reference == prediction)
                / len(pairs),
                4,
            )
            if pairs
            else None
        ),
        "samples": len(pairs),
    }


def save_checkpoint(
    path: Path,
    model: CRNN,
    vocabulary: list[str],
    metrics: dict[str, Any],
    args: argparse.Namespace,
    *,
    optimizer: torch.optim.Optimizer | None = None,
    history: list[dict[str, Any]] | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "version": VERSION,
            "state_dict": model.state_dict(),
            "vocabulary": vocabulary,
            "height": IMAGE_HEIGHT,
            "max_width": args.max_width,
            "metrics": metrics,
            "args": vars(args),
            "optimizer_state_dict": (
                optimizer.state_dict() if optimizer is not None else None
            ),
            "history": history or [],
        },
        path,
    )


def export_onnx(model: CRNN, path: Path, max_width: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    dummy = torch.zeros(1, 1, IMAGE_HEIGHT, max_width)
    model.eval()
    # The dynamo exporter (default in newer PyTorch) cannot decompose the dynamic
    # BiLSTM ``stack`` shape; the legacy TorchScript exporter handles dynamic_axes.
    options: dict[str, Any] = {
        "input_names": ["image"],
        "output_names": ["logits"],
        "dynamic_axes": {"image": {3: "width"}, "logits": {0: "time"}},
        "opset_version": 17,
        "dynamo": False,
    }
    try:
        torch.onnx.export(model, dummy, str(path), **options)
    except TypeError:
        # Older PyTorch builds do not accept the ``dynamo`` keyword.
        options.pop("dynamo", None)
        torch.onnx.export(model, dummy, str(path), **options)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-labels", type=Path, required=True)
    parser.add_argument("--val-labels", type=Path, required=True)
    parser.add_argument("--dict", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--hidden", type=int, default=192)
    parser.add_argument("--dropout", type=float, default=0.2)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument("--warmup-epochs", type=int, default=2)
    parser.add_argument("--patience", type=int, default=10)
    parser.add_argument("--resume", type=Path, default=None)
    parser.add_argument("--beam-width", type=int, default=5)
    parser.add_argument("--beam-samples", type=int, default=500)
    parser.add_argument("--max-width", type=int, default=DEFAULT_MAX_WIDTH)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--seed", type=int, default=20261223)
    parser.add_argument("--export-onnx", type=Path, default=None)
    return parser


def _load_resume_state(
    args: argparse.Namespace,
    vocabulary: list[str],
    device: torch.device,
) -> tuple[dict[str, Any], int, float, list[dict[str, Any]]]:
    """Read a resume checkpoint and align architecture args with it."""
    resume_path = Path(args.resume)
    if not resume_path.is_file():
        raise SystemExit(f"resume checkpoint not found: {resume_path}")
    checkpoint = torch.load(resume_path, map_location=device, weights_only=False)
    if not isinstance(checkpoint, dict) or "state_dict" not in checkpoint:
        raise SystemExit("resume checkpoint is missing state_dict")
    saved_vocabulary = [str(item) for item in checkpoint.get("vocabulary", [])]
    if saved_vocabulary and saved_vocabulary != [str(item) for item in vocabulary]:
        raise SystemExit("resume checkpoint vocabulary does not match --dict")
    saved_args = checkpoint.get("args", {}) or {}
    args.hidden = int(saved_args.get("hidden", args.hidden))
    args.dropout = float(saved_args.get("dropout", args.dropout))
    saved_metrics = checkpoint.get("metrics", {}) or {}
    start_epoch = int(saved_metrics.get("epoch", 0)) + 1
    best_cer = float("inf")
    if saved_metrics.get("cer") is not None:
        best_cer = float(saved_metrics["cer"])
    history = list(checkpoint.get("history", []) or [])
    if not history:
        history_path = resume_path.parent / "training_history.json"
        if history_path.is_file():
            try:
                loaded = json.loads(history_path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    history = loaded
            except (OSError, json.JSONDecodeError):
                history = []
    history = [
        row for row in history if int(row.get("epoch", 0)) < start_epoch
    ]
    print(
        f"resuming from {resume_path} at epoch {start_epoch} "
        f"(hidden={args.hidden}, dropout={args.dropout})",
        flush=True,
    )
    return checkpoint, start_epoch, best_cer, history


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.hidden < 1:
        raise SystemExit("--hidden must be positive")
    if not 0.0 <= args.dropout < 1.0:
        raise SystemExit("--dropout must be between 0 and 1")
    if args.patience < 0:
        raise SystemExit("--patience must be zero or positive")
    if args.beam_width < 1:
        raise SystemExit("--beam-width must be positive")
    if args.beam_samples < 0:
        raise SystemExit("--beam-samples must be zero or positive")
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    vocabulary = read_dictionary(args.dict)
    train_samples = read_label_file(args.train_labels)
    val_samples = read_label_file(args.val_labels)
    if not train_samples or not val_samples:
        raise SystemExit("train and validation label files must both be non-empty")
    train_dataset = LineDataset(
        train_samples,
        vocabulary,
        max_width=args.max_width,
        augment=True,
        seed=args.seed,
    )
    val_dataset = LineDataset(
        val_samples, vocabulary, max_width=args.max_width, seed=args.seed
    )
    train_loader = DataLoader(
        train_dataset,
        batch_size=args.batch_size,
        shuffle=True,
        collate_fn=collate,
        num_workers=args.workers,
        drop_last=False,
    )
    val_loader = DataLoader(
        val_dataset,
        batch_size=args.batch_size,
        shuffle=False,
        collate_fn=collate,
        num_workers=args.workers,
    )
    resume_checkpoint: dict[str, Any] | None = None
    start_epoch = 1
    best_cer = float("inf")
    history: list[dict[str, Any]] = []
    if args.resume is not None:
        resume_checkpoint, start_epoch, best_cer, history = _load_resume_state(
            args, vocabulary, device
        )
    model = CRNN(
        classes=len(vocabulary), hidden=args.hidden, dropout=args.dropout
    ).to(device)
    criterion = nn.CTCLoss(blank=BLANK_INDEX, zero_infinity=True)
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=args.learning_rate, weight_decay=1e-4
    )
    if resume_checkpoint is not None:
        model.load_state_dict(resume_checkpoint["state_dict"])
        optimizer_state = resume_checkpoint.get("optimizer_state_dict")
        if optimizer_state:
            try:
                optimizer.load_state_dict(optimizer_state)
            except (KeyError, ValueError) as exc:
                print(f"warning: could not restore optimizer state: {exc}", flush=True)
    if start_epoch > args.epochs:
        print(
            f"warning: checkpoint is already at epoch {start_epoch - 1}; "
            f"pass --epochs > {start_epoch - 1} to continue training",
            flush=True,
        )
    epochs_without_improvement = 0
    for epoch in range(start_epoch, args.epochs + 1):
        learning_rate = learning_rate_for_epoch(
            args.learning_rate,
            epoch,
            args.epochs,
            warmup_epochs=args.warmup_epochs,
        )
        for group in optimizer.param_groups:
            group["lr"] = learning_rate
        loss = train_epoch(
            model, train_loader, criterion, optimizer, device, vocabulary
        )
        metrics = validate(model, val_loader, device, vocabulary)
        cer = metrics["cer"] if metrics["cer"] is not None else float("inf")
        history.append(
            {
                "epoch": epoch,
                "loss": round(loss, 4),
                "lr": round(learning_rate, 8),
                **metrics,
            }
        )
        print(
            f"epoch {epoch}/{args.epochs}  lr={learning_rate:.2e}  loss={loss:.4f}  "
            f"val_cer={metrics['cer']}  exact={metrics['exact']}  best={best_cer:.4f}",
            flush=True,
        )
        if cer < best_cer:
            best_cer = cer
            epochs_without_improvement = 0
            save_checkpoint(
                args.output,
                model,
                vocabulary,
                {**metrics, "epoch": epoch, "loss": round(loss, 4)},
                args,
                optimizer=optimizer,
                history=history,
            )
        else:
            epochs_without_improvement += 1
            if args.patience > 0 and epochs_without_improvement >= args.patience:
                print(
                    f"early stopping after {args.patience} epochs without improvement "
                    f"(best val_cer={best_cer:.4f})",
                    flush=True,
                )
                break
    output_path = Path(args.output)
    if not output_path.is_file():
        save_checkpoint(
            output_path,
            model,
            vocabulary,
            {
                "epoch": start_epoch - 1,
                "cer": best_cer if math.isfinite(best_cer) else None,
            },
            args,
            optimizer=optimizer,
            history=history,
        )
    (output_path.parent / "training_history.json").write_text(
        json.dumps(history, indent=2) + "\n", encoding="utf-8"
    )
    best_checkpoint = torch.load(
        output_path, map_location=device, weights_only=False
    )
    model.load_state_dict(best_checkpoint["state_dict"])
    model.to(device).eval()
    greedy_metrics = validate(model, val_loader, device, vocabulary)
    if args.beam_width > 1:
        beam_metrics = validate(
            model,
            val_loader,
            device,
            vocabulary,
            beam_width=args.beam_width,
            limit=args.beam_samples,
        )
        greedy_subset = (
            validate(
                model,
                val_loader,
                device,
                vocabulary,
                limit=args.beam_samples,
            )
            if args.beam_samples
            else greedy_metrics
        )
    else:
        beam_metrics = greedy_metrics
        greedy_subset = greedy_metrics
    print(
        f"final greedy validation: val_cer={greedy_metrics['cer']} "
        f"exact={greedy_metrics['exact']} samples={greedy_metrics['samples']}",
        flush=True,
    )
    print(
        f"same-sample greedy baseline (samples={greedy_subset['samples']}): "
        f"val_cer={greedy_subset['cer']} exact={greedy_subset['exact']}",
        flush=True,
    )
    print(
        f"final beam validation (width={args.beam_width}, "
        f"samples={beam_metrics['samples']}): val_cer={beam_metrics['cer']} "
        f"exact={beam_metrics['exact']}",
        flush=True,
    )
    report = {
        "greedy": greedy_metrics,
        "greedy_same_samples": greedy_subset,
        "beam": beam_metrics,
        "beam_width": args.beam_width,
        "beam_samples": args.beam_samples,
    }
    (output_path.parent / "validation_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    best_checkpoint["metrics"] = {
        **(best_checkpoint.get("metrics") or {}),
        "greedy_validation": greedy_metrics,
        "greedy_same_samples_validation": greedy_subset,
        "beam_validation": beam_metrics,
    }
    torch.save(best_checkpoint, output_path)
    print(f"saved best checkpoint to {output_path} (val_cer={best_cer})")
    if args.export_onnx is not None:
        model.to("cpu").eval()
        export_onnx(model, args.export_onnx, args.max_width)
        vocabulary_path = args.export_onnx.with_name(
            args.export_onnx.name + ".vocab.json"
        )
        vocabulary_path.write_text(
            json.dumps(
                {
                    "version": VERSION,
                    "vocabulary": vocabulary,
                    "height": IMAGE_HEIGHT,
                    "max_width": args.max_width,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"exported ONNX to {args.export_onnx}")
        print(f"exported vocabulary to {vocabulary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
