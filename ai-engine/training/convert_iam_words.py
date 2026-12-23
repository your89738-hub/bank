"""Convert the IAM word database (words.txt + word images) to a training CSV (offline).

Some IAM Kaggle mirrors ship only word images plus `words.txt` - no `lines.txt`.
This tool reads `words.txt`, matches each word ID to its image, and writes
`image,text,group` rows (`group` = IAM writer ID) for `import_lines.py`.

Format assumptions (documented because mirrors differ):
- each non-comment line is whitespace-separated; field 0 is the word ID, field 1 is the
  status (`ok`/`err`), field 2 is the writer ID, and the transcription is the last field
  (`--text-from-end N` to take more than one trailing field);
- images live under `words/<writer>/<form-prefix>/<word-id>*.png`.

Check the IAM licence before use. The output is a dataset artifact: keep it outside the
repository.

Usage (from `ai-engine/`):

    ..\\.venv\\Scripts\\python.exe training\\convert_iam_words.py ^
        --iam-root /kaggle/input/iam-handwriting-word-database ^
        --output-csv /content/iam_words.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}


@dataclass(frozen=True)
class IamWord:
    word_id: str
    writer: str
    text: str
    image: Path


def find_words_file(root: str | Path) -> Path:
    base = Path(root)
    for candidate in (base / "words.txt", base / "ascii" / "words.txt"):
        if candidate.is_file():
            return candidate
    matches = sorted(base.rglob("words.txt"))
    if not matches:
        raise FileNotFoundError(f"IAM words.txt not found under {base}")
    return matches[0]


def find_words_dir(root: str | Path, words_file: Path) -> Path:
    base = Path(root)
    for candidate in (base / "words", words_file.parent / "words"):
        if candidate.is_dir():
            return candidate
    matches = [path for path in base.rglob("words") if path.is_dir()]
    if not matches:
        raise FileNotFoundError(f"IAM words image directory not found under {base}")
    return matches[0]


def _index_images(words_dir: Path) -> dict[str, list[Path]]:
    """Index images by full stem and by two-segment form prefix in one walk."""
    index: dict[str, list[Path]] = {}
    for item in words_dir.rglob("*"):
        if not item.is_file() or item.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        index.setdefault(item.stem, []).append(item)
        prefix = "-".join(item.stem.split("-")[:2])
        index.setdefault(prefix, []).append(item)
    return index


def _image_for(index: dict[str, list[Path]], word_id: str) -> Path | None:
    exact = index.get(word_id)
    if exact:
        return min(exact)
    prefix = "-".join(word_id.split("-")[:2])
    partial = [
        item for item in index.get(prefix, []) if item.stem.startswith(word_id)
    ]
    return min(partial) if partial else None


def parse_words(
    root: str | Path, *, text_from_end: int = 1
) -> tuple[list[IamWord], dict[str, int]]:
    base = Path(root)
    words_file = find_words_file(base)
    words_dir = find_words_dir(base, words_file)
    index = _index_images(words_dir)
    rows: list[IamWord] = []
    skipped = {"missing_image": 0, "malformed": 0}
    for line in words_file.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) < 4 or parts[1] not in {"ok", "err"}:
            skipped["malformed"] += 1
            continue
        word_id = parts[0]
        writer = parts[2]
        text = " ".join(parts[-text_from_end:]).strip()
        image = _image_for(index, word_id)
        if image is None:
            skipped["missing_image"] += 1
            continue
        if not text:
            skipped["malformed"] += 1
            continue
        rows.append(IamWord(word_id=word_id, writer=writer, text=text, image=image))
    return rows, skipped


def convert_iam_words(
    root: str | Path,
    output_csv: str | Path,
    *,
    text_from_end: int = 1,
    allow_inside_repo: bool = False,
) -> dict[str, int]:
    output = Path(output_csv).expanduser().resolve()
    if not allow_inside_repo:
        try:
            output.relative_to(REPO_ROOT.resolve())
        except ValueError:
            pass
        else:
            raise ValueError(
                "refusing to write an IAM dataset inside the repository; "
                "choose a temporary directory outside it"
            )
    rows, skipped = parse_words(root, text_from_end=text_from_end)
    if not rows:
        raise ValueError("no IAM words with both an image and a transcription")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["image", "text", "group"])
        for row in rows:
            writer.writerow([str(row.image), row.text, row.writer])
    return {
        "words": len(rows),
        "writers": len({row.writer for row in rows}),
        **skipped,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iam-root", type=Path, required=True)
    parser.add_argument("--output-csv", type=Path, required=True)
    parser.add_argument(
        "--text-from-end",
        type=int,
        default=1,
        help="number of trailing fields that make up the transcription",
    )
    parser.add_argument("--allow-inside-repo", action="store_true")
    args = parser.parse_args(argv)
    try:
        stats = convert_iam_words(
            args.iam_root,
            args.output_csv,
            text_from_end=args.text_from_end,
            allow_inside_repo=args.allow_inside_repo,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        f"wrote {stats['words']} words from {stats['writers']} writers "
        f"(skipped: {stats['missing_image']} missing images, "
        f"{stats['malformed']} malformed) to {args.output_csv}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
