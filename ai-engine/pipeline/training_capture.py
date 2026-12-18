"""Best-effort D50 training capture from an approved consented form.

Runs only after a human approves a form whose uploader opted in through
`training_consent`. The backend validates and encrypts each candidate before storage and
swallows any capture failure so approval can never be blocked by training. This module
only crops boxes defined by the template; it does not write files or call external
services.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import cv2
import numpy as np

from pipeline.digits import crop_box
from pipeline.handwriting import HANDWRITING_FIELDS
from pipeline.preprocess import preprocess_image
from pipeline.template import FormTemplate, load_template

MAX_LABEL_LENGTH = 300
MAX_CANDIDATES = 80


def _encode_png(roi: np.ndarray) -> bytes | None:
    if roi.size == 0:
        return None
    success, encoded = cv2.imencode(".png", roi)
    if not success:
        return None
    return encoded.tobytes()


def _union_box(field: Any) -> Any:
    from pipeline.template import Box

    cells = tuple(field.cells)
    x0 = min(cell.x for cell in cells)
    y0 = min(cell.y for cell in cells)
    x1 = max(cell.x2 for cell in cells)
    y1 = max(cell.y2 for cell in cells)
    return Box(x=x0, y=y0, width=x1 - x0, height=y1 - y0)


def capture_training_samples(
    image: bytes | bytearray | str,
    fields: Mapping[str, Any],
    *,
    template: FormTemplate | str | None = None,
) -> list[dict[str, Any]]:
    """Return encrypted-pool-ready candidates `{field, kind, label, crop_png}`."""
    resolved_template = (
        template if isinstance(template, FormTemplate) else load_template(template)
    )
    page = preprocess_image(image, resolved_template)
    if page.warnings:
        return []
    canonical = page.canonical
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for name, field in resolved_template.fields.items():
        if len(candidates) >= MAX_CANDIDATES:
            break
        value = fields.get(name)
        if value is None or isinstance(value, bool):
            continue
        if field.kind == "manual":
            if name not in HANDWRITING_FIELDS or field.box is None:
                continue
            label = str(value).strip()
            if not label or len(label) > MAX_LABEL_LENGTH:
                continue
            key = (name, "handwriting")
            if key in seen:
                continue
            png = _encode_png(crop_box(canonical, field.box))
            if png is None:
                continue
            seen.add(key)
            candidates.append(
                {"field": name, "kind": "handwriting", "label": label, "crop_png": png}
            )
        elif field.kind == "checkbox_group":
            selected = str(value).strip()
            boxes = dict(field.options)
            box = boxes.get(selected)
            if box is None:
                continue
            key = (name, "checkbox")
            if key in seen:
                continue
            png = _encode_png(crop_box(canonical, box))
            if png is None:
                continue
            seen.add(key)
            candidates.append(
                {"field": name, "kind": "checkbox", "label": selected, "crop_png": png}
            )
        elif field.kind in {"digit_cells", "integer_digits"} and field.cells:
            text = str(value).strip()
            if not (len(text) == 1 and text.isdigit()):
                continue
            key = (name, "digit")
            if key in seen:
                continue
            png = _encode_png(crop_box(canonical, _union_box(field)))
            if png is None:
                continue
            seen.add(key)
            candidates.append(
                {"field": name, "kind": "digit", "label": text, "crop_png": png}
            )
    return candidates


__all__ = ["MAX_CANDIDATES", "MAX_LABEL_LENGTH", "capture_training_samples"]
