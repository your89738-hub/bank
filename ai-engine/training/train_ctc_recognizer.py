"""Train a compact CTC handwriting line recognizer on a GPU (D18/D51, offline only).

This is an offline training tool, never imported by the runtime engine. Input is the
output of `prepare_recognition_dataset.py` (`rec_gt_train.txt` / `rec_gt_val.txt` with
`image<TAB>label` lines and `my_dict.txt`). It trains a small CNN + BiLSTM + CTC model
that a T4 Colab GPU handles easily, reports corpus CER, and saves a versioned checkpoint
(optionally ONNX for CPU inference later).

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

from training.metrics import aggregate_character_error_rate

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
        angle = float(self.rng.uniform(-2.0, 2.0))
        scale = float(self.rng.uniform(0.95, 1.05))
        shift_x = float(self.rng.uniform(-0.02, 0.02) * width)
        shift_y = float(self.rng.uniform(-0.02, 0.02) * height)
        matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle, scale)
        matrix[0, 2] += shift_x
        matrix[1, 2] += shift_y
        return cv2.warpAffine(
            image,
            matrix,
            (width, height),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )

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
    def __init__(self, classes: int, hidden: int = 128) -> None:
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
            previous, hidden, num_layers=2, bidirectional=True, batch_first=True
        )
        self.head = nn.Linear(hidden * 2, classes)

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        features = self.cnn(images)
        # Height is collapsed; width stays the CTC time axis.
        features = features.mean(dim=2)
        sequence = features.permute(0, 2, 1)
        encoded, _ = self.lstm(sequence)
        return self.head(encoded)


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
) -> dict[str, float | None]:
    model.eval()
    pairs: list[tuple[str, str]] = []
    for batch in loader:
        logits = model(batch["images"].to(device))
        predictions = greedy_decode(logits, vocabulary)
        pairs.extend(zip(batch["labels"], predictions))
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
        "samples": float(len(pairs)),
    }


def save_checkpoint(
    path: Path,
    model: CRNN,
    vocabulary: list[str],
    metrics: dict[str, Any],
    args: argparse.Namespace,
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
    parser.add_argument("--hidden", type=int, default=128)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument("--max-width", type=int, default=DEFAULT_MAX_WIDTH)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--seed", type=int, default=20261223)
    parser.add_argument("--export-onnx", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
    model = CRNN(classes=len(vocabulary), hidden=args.hidden).to(device)
    criterion = nn.CTCLoss(blank=BLANK_INDEX, zero_infinity=True)
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=args.learning_rate, weight_decay=1e-4
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)
    best_cer = float("inf")
    history: list[dict[str, Any]] = []

    for epoch in range(1, args.epochs + 1):
        loss = train_epoch(
            model, train_loader, criterion, optimizer, device, vocabulary
        )
        metrics = validate(model, val_loader, device, vocabulary)
        scheduler.step()
        cer = metrics["cer"] if metrics["cer"] is not None else float("inf")
        history.append({"epoch": epoch, "loss": round(loss, 4), **metrics})
        print(
            f"epoch {epoch}/{args.epochs}  loss={loss:.4f}  "
            f"val_cer={metrics['cer']}  exact={metrics['exact']}",
            flush=True,
        )
        if cer <= best_cer:
            best_cer = cer
            save_checkpoint(
                args.output,
                model,
                vocabulary,
                {**metrics, "epoch": epoch, "loss": round(loss, 4)},
                args,
            )
    (Path(args.output).parent / "training_history.json").write_text(
        json.dumps(history, indent=2) + "\n", encoding="utf-8"
    )
    print(f"saved best checkpoint to {args.output} (val_cer={best_cer})")
    if args.export_onnx is not None:
        checkpoint = torch.load(args.output, map_location="cpu", weights_only=False)
        model.load_state_dict(checkpoint["state_dict"])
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
