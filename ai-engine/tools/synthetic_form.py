"""Render the provisional template and synthetic forms for tests and visual checks.

This is a development/test tool only. It is never imported by the runtime engine, and
the synthetic images are not part of the bank's 200-form evaluation corpus (D20/D26).
"""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.template import (
    PROVISIONAL_TEMPLATE_PATH,
    Box,
    FieldDef,
    FormTemplate,
    load_template,
)

FONT_CANDIDATES = {
    "header": ["arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf"],
    "label": ["arial.ttf", "calibri.ttf", "segoeui.ttf", "DejaVuSans.ttf"],
    "digits": [
        "segoepr.ttf",
        "Inkfree.ttf",
        "comic.ttf",
        "segoesc.ttf",
        "segoepr.ttf",
        "times.ttf",
        "arial.ttf",
    ],
}
FONT_DIRS = [
    Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/truetype/liberation"),
]


def _load_font(names: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in names:
        for folder in FONT_DIRS:
            path = folder / name
            if path.is_file():
                try:
                    return ImageFont.truetype(str(path), size=size)
                except OSError:
                    continue
    return ImageFont.load_default()


def _short_label(field: FieldDef) -> str:
    labels = {
        "nrc_township": "2. NRC number",
        "nrc_serial": "NRC serial digits",
        "date_of_birth": "3. Date of birth",
        "phone_number": "4. Phone number",
        "initial_deposit": "7. Initial deposit (MMK)",
    }
    return labels.get(field.name, field.label)


def _decorations(template: FormTemplate) -> list[dict[str, Any]]:
    if template.source_path is None:
        return []
    try:
        raw = json.loads(template.source_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    decorations = raw.get("decorations", [])
    return decorations if isinstance(decorations, list) else []


def _default_template() -> FormTemplate:
    """Synthetic fixtures default to the provisional layout (D48)."""
    return load_template(PROVISIONAL_TEMPLATE_PATH)


def _draw_cell_border(draw: ImageDraw.ImageDraw, box: Box, color: int = 80, pad: int = 4) -> None:
    draw.rectangle(
        [box.x - pad, box.y - pad, box.x2 + pad - 1, box.y2 + pad - 1],
        outline=color,
        width=2,
    )


def _draw_safe_cell_border(draw: ImageDraw.ImageDraw, box: Box, color: int = 80) -> None:
    """Draw a thin outline just outside the ROI so a blank cell stays ink-free."""
    draw.rectangle(
        [box.x - 1, box.y - 1, box.x2, box.y2],
        outline=color,
        width=1,
    )


def render_blank(template: FormTemplate | None = None) -> Image.Image:
    template = template or _default_template()
    provisional = template.version == "v1-provisional"
    if (
        not provisional
        and template.reference_image is not None
        and Path(template.reference_image).is_file()
    ):
        with Image.open(template.reference_image) as reference:
            image = reference.convert("L")
            if image.size != (template.width, template.height):
                image = image.resize((template.width, template.height))
            return image.copy()
    image = Image.new("L", (template.width, template.height), 252)
    draw = ImageDraw.Draw(image)
    ink = 30
    frame = template.page_frame
    draw.rectangle(
        [frame.x, frame.y, frame.x2 - 1, frame.y2 - 1],
        outline=ink,
        width=4,
    )
    draw.text((80, 58), "OPENFLOW BANK", fill=ink, font=_load_font(FONT_CANDIDATES["header"], 36))
    draw.text(
        (80, 106),
        "ACCOUNT OPENING FORM",
        fill=ink,
        font=_load_font(FONT_CANDIDATES["header"], 24),
    )
    draw.line([80, 154, 920, 154], fill=ink, width=2)

    label_font = _load_font(FONT_CANDIDATES["label"], 19)
    small_font = _load_font(FONT_CANDIDATES["label"], 13)
    for field in template.fields.values():
        if field.kind == "manual" and field.box is not None:
            box = field.box
            if provisional:
                draw.text((box.x, box.y - 30), _short_label(field), fill=ink, font=label_font)
            else:
                draw.text(
                    (box.x, max(frame.y + 2, box.y - 16)),
                    _short_label(field)[:32],
                    fill=ink,
                    font=small_font,
                )
            draw.rectangle(
                [box.x, box.y, box.x2 - 1, box.y2 - 1],
                outline=90,
                width=2,
            )
        elif field.kind in {"digit_cells", "date_digits", "integer_digits"}:
            first = field.cells[0]
            if provisional:
                if field.name == "nrc_township":
                    draw.text((80, first.y + 18), _short_label(field), fill=ink, font=label_font)
                    slash_font = _load_font(FONT_CANDIDATES["label"], 30)
                    draw.text((401, first.y + 34), "/", fill=ink, font=slash_font, anchor="mm")
                elif field.name != "nrc_serial":
                    draw.text((80, first.y + 18), _short_label(field), fill=ink, font=label_font)
                for cell in field.cells:
                    _draw_cell_border(draw, cell)
            else:
                draw.text(
                    (4, max(frame.y + 2, first.y - 14)),
                    _short_label(field)[:18],
                    fill=ink,
                    font=small_font,
                )
                for cell in field.cells:
                    _draw_safe_cell_border(draw, cell)
        elif field.kind == "checkbox_group":
            first_box = field.options[0][1]
            if provisional:
                draw.text((80, first_box.y + 8), _short_label(field), fill=ink, font=label_font)
                option_font = _load_font(FONT_CANDIDATES["label"], 21)
                for value, box in field.options:
                    _draw_cell_border(draw, box)
                    draw.text(
                        (box.x2 + 14, box.y + 8),
                        value,
                        fill=ink,
                        font=option_font,
                    )
            else:
                draw.text(
                    (4, first_box.y),
                    _short_label(field)[:8],
                    fill=ink,
                    font=small_font,
                )
                for _, box in field.options:
                    _draw_safe_cell_border(draw, box)

    if provisional:
        hint_font = _load_font(FONT_CANDIDATES["label"], 12)
        for decoration in _decorations(template):
            if decoration.get("kind") != "box":
                continue
            raw_box = decoration.get("box")
            if not isinstance(raw_box, dict):
                continue
            box = Box.from_dict(raw_box)
            draw.rectangle([box.x, box.y, box.x2 - 1, box.y2 - 1], outline=90, width=2)
            hint = decoration.get("hint")
            if hint:
                draw.text(
                    (box.x + box.width / 2, box.y + box.height / 2),
                    str(hint),
                    fill=125,
                    font=hint_font,
                    anchor="mm",
                )

        draw.text(
            (80, 1062),
            "Digits, checkboxes and fixed vocabulary are machine-read (D18).",
            fill=115,
            font=small_font,
        )
        draw.text(
            (80, 1082),
            "Full name and address are entered by staff; branch comes from the uploader.",
            fill=115,
            font=small_font,
        )
        draw.rectangle([80, 1140, 919, 1319], outline=115, width=2)
        draw.text((96, 1154), "For bank use only", fill=115, font=small_font)
    return image


def _paste_glyph(
    form: Image.Image,
    box: Box,
    character: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    *,
    angle: float,
    ink: int,
    offset: tuple[int, int],
) -> None:
    glyph = Image.new("L", (box.width, box.height), 255)
    draw = ImageDraw.Draw(glyph)
    draw.text(
        (box.width / 2 + offset[0], box.height / 2 + offset[1]),
        character,
        fill=ink,
        font=font,
        anchor="mm",
    )
    if abs(angle) > 0.01:
        glyph = glyph.rotate(
            angle,
            resample=Image.BICUBIC,
            fillcolor=255,
            center=(box.width / 2, box.height / 2),
        )
    region = form.crop((box.x, box.y, box.x2, box.y2))
    darker = Image.fromarray(np.minimum(np.asarray(region), np.asarray(glyph)).astype(np.uint8))
    form.paste(darker, (box.x, box.y))


def _write_digits(
    form: Image.Image,
    field: FieldDef,
    digits: str,
    rng: np.random.Generator,
    *,
    align: str = "left",
) -> None:
    if not digits:
        return
    if len(digits) > len(field.cells):
        raise ValueError(f"too many digits for {field.name}: {digits!r}")
    cells = list(field.cells)
    start = 0 if align == "left" else len(cells) - len(digits)
    for index, character in enumerate(digits):
        box = cells[start + index]
        font_name = FONT_CANDIDATES["digits"][int(rng.integers(0, len(FONT_CANDIDATES["digits"])))]
        font_size = int(min(box.height * rng.uniform(0.68, 0.80), box.width * 1.05))
        font = _load_font([font_name, "arial.ttf"], max(20, font_size))
        _paste_glyph(
            form,
            box,
            character,
            font,
            angle=float(rng.uniform(-7.0, 7.0)),
            ink=int(rng.integers(12, 58)),
            offset=(int(rng.integers(-1, 2)), int(rng.integers(-1, 2))),
        )


def _draw_mark(draw: ImageDraw.ImageDraw, box: Box, rng: np.random.Generator) -> None:
    width = max(3, round(min(box.width, box.height) * rng.uniform(0.09, 0.13)))
    ink = int(rng.integers(12, 55))
    style = str(rng.choice(["tick", "tick", "cross", "fill"]))

    def point(fx: float, fy: float) -> tuple[float, float]:
        jitter_x = float(rng.uniform(-0.04, 0.04)) * box.width
        jitter_y = float(rng.uniform(-0.04, 0.04)) * box.height
        return (box.x + fx * box.width + jitter_x, box.y + fy * box.height + jitter_y)

    if style == "tick":
        points = [point(0.18, 0.52), point(0.42, 0.78), point(0.84, 0.20)]
        draw.line(points, fill=ink, width=width, joint="curve")
    elif style == "cross":
        draw.line([point(0.20, 0.20), point(0.82, 0.80)], fill=ink, width=width)
        draw.line([point(0.82, 0.20), point(0.20, 0.80)], fill=ink, width=width)
    else:
        draw.ellipse(
            [
                box.x + int(0.22 * box.width),
                box.y + int(0.22 * box.height),
                box.x2 - int(0.22 * box.width),
                box.y2 - int(0.22 * box.height),
            ],
            fill=ink,
        )


def _normalise_digits(value: Any) -> str:
    if isinstance(value, int):
        return str(value)
    text = str(value).strip()
    return "".join(ch for ch in text if ch.isdigit())


def _iso_to_ddmmyyyy(value: str) -> str:
    raw = str(value)
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        return raw[8:10] + raw[5:7] + raw[0:4]
    return raw


def render_form(
    values: Mapping[str, Any] | None = None,
    *,
    seed: int = 0,
    template: FormTemplate | None = None,
) -> Image.Image:
    template = template or _default_template()
    values = values or {}
    rng = np.random.default_rng(seed)
    form = render_blank(template)
    draw = ImageDraw.Draw(form)

    field_values = dict(values)
    for name, field in template.fields.items():
        if name not in field_values or field_values[name] is None:
            continue
        value = field_values[name]
        if field.kind == "date_digits":
            raw = _iso_to_ddmmyyyy(str(value))
            digits = _normalise_digits(raw)
            if digits:
                _write_digits(form, field, digits, rng, align="left")
        elif field.kind == "digit_cells":
            digits = _normalise_digits(value)
            if digits:
                _write_digits(form, field, digits, rng, align="left")
        elif field.kind == "integer_digits":
            digits = _normalise_digits(value)
            if digits:
                _write_digits(form, field, digits, rng, align="right")
        elif field.kind == "checkbox_group":
            selected = str(value)
            boxes = dict(field.options)
            if selected not in boxes:
                raise ValueError(f"unknown {name}: {selected}")
            _draw_mark(draw, boxes[selected], rng)
        # Manual fields are human-entered and intentionally never rendered.
    return form


def fields_has(template: FormTemplate, name: str) -> bool:
    return name in template.fields


def render_scan(
    values: Mapping[str, Any] | None = None,
    *,
    seed: int = 0,
    template: FormTemplate | None = None,
    margin: int = 48,
    rotate_deg: float = 0.0,
    jitter: float = 0.0,
    noise: float = 0.0,
    blur: float = 0.0,
    jpeg_quality: int | None = None,
) -> bytes:
    """Render a form, then simulate a skew/perspective scan and encode as PNG/JPEG."""
    template = template or _default_template()
    form = render_form(values, seed=seed, template=template)
    source = np.asarray(form, dtype=np.uint8)
    height, width = source.shape
    canvas_w = width + 2 * margin
    canvas_h = height + 2 * margin
    rng = np.random.default_rng(seed + 10_000)

    tl = np.array([0.0, 0.0])
    tr = np.array([float(width), 0.0])
    br = np.array([float(width), float(height)])
    bl = np.array([0.0, float(height)])
    src_corners = np.float32([tl, tr, br, bl])
    dst_corners = np.float32(
        [
            [margin, margin],
            [margin + width, margin],
            [margin + width, margin + height],
            [margin, margin + height],
        ]
    )
    if jitter > 0:
        dst_corners = dst_corners + rng.uniform(-jitter, jitter, size=(4, 2)).astype(np.float32)
    if abs(rotate_deg) > 1e-6:
        center = np.array([canvas_w / 2.0, canvas_h / 2.0], dtype=np.float32)
        theta = math.radians(rotate_deg)
        cos_t, sin_t = math.cos(theta), math.sin(theta)
        offset = dst_corners - center
        rotated = np.empty_like(offset)
        rotated[:, 0] = offset[:, 0] * cos_t - offset[:, 1] * sin_t
        rotated[:, 1] = offset[:, 0] * sin_t + offset[:, 1] * cos_t
        dst_corners = (rotated + center).astype(np.float32)

    matrix = cv2.getPerspectiveTransform(src_corners, dst_corners)
    background = float(rng.uniform(232, 250))
    warped = cv2.warpPerspective(
        source,
        matrix,
        (canvas_w, canvas_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=background,
    )
    if blur > 0:
        warped = cv2.GaussianBlur(warped, (0, 0), blur)
    if noise > 0:
        noisy = warped.astype(np.float32) + rng.normal(0.0, noise, size=warped.shape)
        warped = np.clip(noisy, 0, 255).astype(np.uint8)

    out = io.BytesIO()
    image = Image.fromarray(warped, mode="L")
    if jpeg_quality is not None:
        image.save(out, format="JPEG", quality=jpeg_quality)
    else:
        image.save(out, format="PNG")
    return out.getvalue()


def render_photo(
    values: Mapping[str, Any] | None = None,
    *,
    seed: int = 0,
    template: FormTemplate | None = None,
    rotate_deg: float = 0.0,
    perspective: float = 0.45,
    crop_ratio: float = 0.0,
    background: int = 42,
    blur: float = 0.6,
    noise: float = 4.0,
    jpeg_quality: int | None = 88,
) -> bytes:
    """Render a synthetic phone-photo-like image (perspective, desk background, crop).

    Test fixture only: simulates the conditions that break contour-based page-frame and
    orientation matching (D46), so feature-homography fallback can be exercised locally
    without real customer forms (D49). It is never imported by the runtime engine.
    """
    template = template or _default_template()
    form = np.asarray(render_form(values, seed=seed, template=template), dtype=np.uint8)
    height, width = form.shape
    rng = np.random.default_rng(seed + 20_000)
    canvas_w = round(width * 1.12)
    canvas_h = round(height * 1.12)
    canvas = np.full((canvas_h, canvas_w), float(background), dtype=np.float32)
    canvas += rng.normal(0.0, 12.0, size=(canvas_h, canvas_w)).astype(np.float32)
    for x in range(0, canvas_w, 43):
        canvas[:, x : x + 2] -= 18.0
    desk = np.clip(canvas, 0, 255).astype(np.uint8)

    paper = np.full_like(form, 255)
    paper[:height, :width] = form
    dx = (canvas_w - width) / 2.0
    dy = (canvas_h - height) / 2.0
    src = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
    dst = np.float32(
        [
            [dx, dy],
            [canvas_w - dx, dy],
            [canvas_w - dx, canvas_h - dy],
            [dx, canvas_h - dy],
        ]
    )
    dst += np.float32(
        [
            [perspective * 120, perspective * 60],
            [-perspective * 80, perspective * 20],
            [-perspective * 50, -perspective * 70],
            [perspective * 90, -perspective * 40],
        ]
    )
    matrix = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(
        paper, matrix, (canvas_w, canvas_h), flags=cv2.INTER_LINEAR, borderValue=255
    )
    mask = cv2.warpPerspective(
        np.full((height, width), 255, dtype=np.uint8),
        matrix,
        (canvas_w, canvas_h),
        flags=cv2.INTER_NEAREST,
        borderValue=0,
    )
    photo = desk.copy()
    photo[mask > 127] = warped[mask > 127]
    if abs(rotate_deg) > 1e-6:
        rotation = cv2.getRotationMatrix2D((canvas_w / 2.0, canvas_h / 2.0), rotate_deg, 1.0)
        photo = cv2.warpAffine(
            photo, rotation, (canvas_w, canvas_h), flags=cv2.INTER_LINEAR, borderValue=background
        )
    if crop_ratio > 0:
        top = round(canvas_h * crop_ratio)
        photo = photo[top:, :]
    if blur > 0:
        photo = cv2.GaussianBlur(photo, (0, 0), blur)
    if noise > 0:
        photo = np.clip(
            photo.astype(np.float32) + rng.normal(0.0, noise, size=photo.shape), 0, 255
        ).astype(np.uint8)
    out = io.BytesIO()
    image = Image.fromarray(photo, mode="L")
    if jpeg_quality is not None:
        image.save(out, format="JPEG", quality=jpeg_quality)
    else:
        image.save(out, format="PNG")
    return out.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--blank", action="store_true")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    if args.blank:
        image = render_blank()
    else:
        image = render_form(
            {
                "nrc_township": "12",
                "nrc_serial": "123456",
                "date_of_birth": "1990-04-12",
                "phone_number": "09123456789",
                "account_type": "Savings",
                "initial_deposit": 50000,
            },
            seed=args.seed,
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.output)
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
