"""Command-line entry point: ``python -m pipeline <image> [--output result.json]``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pipeline.extract import extract_form


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract structured fields from a form image.")
    parser.add_argument("image", type=Path, help="path to the scanned form image")
    parser.add_argument("--template", type=Path, default=None, help="template JSON override")
    parser.add_argument("--output", type=Path, default=None, help="write JSON result to a file")
    args = parser.parse_args(argv)

    try:
        result = extract_form(args.image, template=args.template)
    except Exception as exc:  # noqa: BLE001 - CLI reports failures cleanly
        print(f"error: {exc}", file=sys.stderr)
        return 2
    payload = json.dumps(result.to_dict(), indent=2, ensure_ascii=False)
    if args.output is not None:
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
