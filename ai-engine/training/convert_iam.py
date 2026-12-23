"""Convert IAM Handwriting line data to the CSV used by import_lines.py (offline).

IAM ships `ascii/lines.txt` (metadata + transcription per line) and `lines/<line-id>.png`.
This tool writes `image,text,group` rows with absolute image paths, `group` = writer ID
(writer-grouped splits) and exact transcriptions, then `import_lines.py` builds the CTC
dataset.

Check the IAM licence before use (free for research; commercial deployment needs its own
review). The output is a dataset artifact: keep it outside the repository.

Usage (from `ai-engine/`):

    ..\\.venv\\Scripts\\python.exe training\\convert_iam.py ^
        --iam-root /content/iam --output-csv /content/iam_lines.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
METADATA_FIELDS = 7  # id, status, writer, page, region, line, word count


@dataclass(frozen=True)
class IamLine:
    line_id: str
    writer: str
    text: str
    image: Path


def find_lines_file(root: str | Path) -> Path:
    base = Path(root)
    for candidate in (base / "ascii" / "lines.txt", base / "lines.txt"):
        if candidate.is_file():
            return candidate
    matches = sorted(base.rglob("lines.txt"))
    if not matches:
        raise FileNotFoundError(f"IAM lines.txt not found under {base}")
    return matches[0]


def find_lines_dir(root: str | Path, lines_file: Path) -> Path:
    base = Path(root)
    for candidate in (base / "lines", lines_file.parent.parent / "lines"):
        if candidate.is_dir():
            return candidate
    matches = [path for path in base.rglob("lines") if path.is_dir()]
    if not matches:
        raise FileNotFoundError(f"IAM lines image directory not found under {base}")
    return matches[0]


def parse_lines(root: str | Path) -> tuple[list[IamLine], dict[str, int]]:
    base = Path(root)
    lines_file = find_lines_file(base)
    lines_dir = find_lines_dir(base, lines_file)
    rows: list[IamLine] = []
    skipped = {"missing_image": 0, "malformed": 0}
    for line in lines_file.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) <= METADATA_FIELDS:
            skipped["malformed"] += 1
            continue
        line_id = parts[0]
        writer = parts[2]
        text = " ".join(parts[METADATA_FIELDS:]).strip()
        image = lines_dir / f"{line_id}.png"
        if not text or not image.is_file():
            skipped["missing_image" if not image.is_file() else "malformed"] += 1
            continue
        rows.append(IamLine(line_id=line_id, writer=writer, text=text, image=image))
    return rows, skipped


def convert_iam(
    root: str | Path,
    output_csv: str | Path,
    *,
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
    rows, skipped = parse_lines(root)
    if not rows:
        raise ValueError("no IAM lines with both an image and a transcription")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["image", "text", "group"])
        for row in rows:
            writer.writerow([str(row.image), row.text, row.writer])
    return {
        "lines": len(rows),
        "writers": len({row.writer for row in rows}),
        **skipped,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iam-root", type=Path, required=True)
    parser.add_argument("--output-csv", type=Path, required=True)
    parser.add_argument("--allow-inside-repo", action="store_true")
    args = parser.parse_args(argv)
    try:
        stats = convert_iam(
            args.iam_root, args.output_csv, allow_inside_repo=args.allow_inside_repo
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        f"wrote {stats['lines']} lines from {stats['writers']} writers "
        f"(skipped: {stats['missing_image']} missing images, "
        f"{stats['malformed']} malformed) to {args.output_csv}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
