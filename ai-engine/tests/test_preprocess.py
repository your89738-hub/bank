from __future__ import annotations

import io
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from pipeline.preprocess import (
    ImageDecodeError,
    decode_image,
    preprocess_image,
)
from pipeline.template import PROVISIONAL_TEMPLATE_PATH, load_template
from tools.synthetic_form import render_blank, render_photo, render_scan

TEMPLATE = load_template(PROVISIONAL_TEMPLATE_PATH)


def _encode(image: Image.Image, fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def test_decode_supported_formats() -> None:
    blank = render_blank().resize((300, 420))
    for fmt in ("PNG", "JPEG", "TIFF", "WEBP"):
        data = _encode(blank, fmt)
        gray = decode_image(data)
        assert gray.dtype == np.uint8
        assert gray.ndim == 2
        assert gray.shape == (420, 300)


def test_decode_honours_exif_orientation() -> None:
    image = Image.new("L", (300, 500), 255)
    exif = image.getexif()
    exif[274] = 6  # rotate 90 degrees on display
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    decoded = decode_image(buffer.getvalue())
    assert decoded.shape == (300, 500)


def test_decode_composites_transparency_over_white() -> None:
    rgba = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    decoded = decode_image(_encode(rgba))
    assert decoded.shape == (200, 200)
    assert int(decoded.min()) >= 250


def test_decode_rejects_bad_inputs() -> None:
    with pytest.raises(ImageDecodeError):
        decode_image(b"")
    with pytest.raises(ImageDecodeError):
        decode_image(b"not an image")
    with pytest.raises(ImageDecodeError):
        decode_image(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    with pytest.raises(ImageDecodeError):
        decode_image(Image.new("L", (50, 50), 255).tobytes())
    with pytest.raises(ImageDecodeError):
        decode_image("missing-file.png")  # type: ignore[arg-type]
    with pytest.raises(ImageDecodeError):
        decode_image(12345)  # type: ignore[arg-type]


def test_decode_rejects_too_small_image() -> None:
    buffer = io.BytesIO()
    Image.new("L", (40, 80), 255).save(buffer, format="PNG")
    with pytest.raises(ImageDecodeError):
        decode_image(buffer.getvalue())


def test_preprocess_blank_form_detects_page_quad() -> None:
    page = preprocess_image(render_scan(seed=3), TEMPLATE)
    assert page.detection.method == "quad"
    assert page.detection.confidence > 0.8
    assert page.canonical.shape == (TEMPLATE.height, TEMPLATE.width)
    assert page.detection.as_dict()["method"] == "quad"
    assert len(page.homography) == 3
    assert page.warnings == []


def test_preprocess_fallback_when_no_frame_is_detectable() -> None:
    rng = np.random.default_rng(4)
    noise = rng.integers(240, 256, size=(600, 500), dtype=np.uint8)
    noise[280:320, 230:270] = 20
    data = _encode(Image.fromarray(noise, mode="L"))
    page = preprocess_image(data, TEMPLATE)
    assert page.detection.method in {"full_frame", "ink_bbox"}
    assert page.detection.confidence < 0.5
    assert "page_frame_not_detected" in page.warnings
    assert page.canonical.shape == (TEMPLATE.height, TEMPLATE.width)


def test_preprocess_handles_rotated_and_noisy_scan() -> None:
    data = render_scan(seed=5, rotate_deg=4.0, jitter=5.0, noise=4.0, blur=0.6, margin=70)
    page = preprocess_image(data, TEMPLATE)
    assert page.detection.method == "quad"
    assert page.warnings == []


def test_preprocess_normalizes_shadow_and_vignette() -> None:
    raw = render_scan(seed=5)
    gray = np.asarray(Image.open(io.BytesIO(raw)).convert("L"), dtype=np.float32)
    shadow = np.clip(
        gray * np.linspace(0.55, 1.0, gray.shape[1], dtype=np.float32)[None, :], 0, 255
    ).astype(np.uint8)
    vignette = np.clip(
        gray
        * (
            0.45
            + 0.55
            * np.exp(
                -((np.arange(gray.shape[0]) / gray.shape[0] - 0.5) ** 2) / 0.08
            )
        ).astype(np.float32)[:, None],
        0,
        255,
    ).astype(np.uint8)
    for image in (shadow, vignette):
        page = preprocess_image(_encode(Image.fromarray(image, mode="L")), TEMPLATE)
        assert page.detection.method == "quad"
        assert page.warnings == []
        assert page.detection.orientation_correlation is not None
        assert page.detection.orientation_correlation > 0.7


def test_preprocess_prefers_inner_printed_frame_over_outer_rectangle() -> None:
    scan = Image.open(io.BytesIO(render_scan(seed=5, margin=120))).convert("L")
    width, height = scan.size
    canvas = Image.new("L", (width + 160, height + 160), 245)
    canvas.paste(scan, (80, 80))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([15, 15, canvas.size[0] - 16, canvas.size[1] - 16], outline=40, width=5)
    page = preprocess_image(_encode(canvas), TEMPLATE)
    assert page.detection.method == "quad"
    assert page.warnings == []
    # The chosen frame is the inner form frame, not the large outer rectangle:
    # corners must lie well inside the canvas, not at the outer bed edges.
    assert page.detection.corners is not None
    xs = [corner[0] for corner in page.detection.corners]
    ys = [corner[1] for corner in page.detection.corners]
    assert min(xs) > 80 and min(ys) > 80


def test_preprocess_selects_orientation_from_template_reference() -> None:
    upright = Image.open(io.BytesIO(render_scan(seed=21, margin=200))).convert("L")
    expected_shifts = {0: 0, 90: 3, 180: 2, 270: 1}
    for degrees, shift in expected_shifts.items():
        image = (
            upright
            if degrees == 0
            else upright.rotate(degrees, expand=True, fillcolor=246)
        )
        page = preprocess_image(_encode(image), TEMPLATE)
        detection = page.detection.as_dict()
        assert detection["method"] == "quad"
        assert detection["orientation_shift"] == shift, degrees
        assert detection["orientation_correlation"] is not None
        assert detection["orientation_correlation"] > 0.7
        assert detection["orientation_margin"] is not None
        assert detection["orientation_margin"] > 0.3
        assert page.warnings == []


def test_preprocess_warns_when_reference_image_is_unavailable() -> None:
    template = replace(TEMPLATE, reference_image=None)
    page = preprocess_image(render_scan(seed=5), template)
    assert page.detection.method == "quad"
    assert page.detection.orientation_shift is None
    assert page.warnings == ["page_orientation_unverified"]


def test_preprocess_v2_blank_reference_is_detected_and_oriented() -> None:
    template = load_template()
    page = preprocess_image(template.reference_image.read_bytes(), template)
    detection = page.detection.as_dict()

    assert page.canonical.shape == (template.height, template.width)
    assert detection["method"] == "quad"
    assert detection["confidence"] > 0.9
    assert detection["orientation_shift"] == 0
    assert detection["orientation_correlation"] > 0.99
    assert detection["orientation_margin"] > 0.9
    assert page.warnings == []


V2_PHOTO_VALUES = {
    "date_of_birth": "1990-04-12",
    "form_date": "2026-12-17",
    "currency": "FCY",
    "account_type": "Call",
    "gender": "Female",
    "marital_status": "Married",
    "nationality": "Other",
    "education": "Graduate",
    "occupation": "Self-employed",
}


def test_preprocess_feature_alignment_recovers_angled_and_cropped_photos() -> None:
    template = load_template()
    cases = (
        ("perspective", {"rotate_deg": 0.0, "perspective": 0.55, "crop_ratio": 0.0}),
        ("rotated_crop", {"rotate_deg": 90.0, "perspective": 0.35, "crop_ratio": 0.08}),
    )
    for index, (label, options) in enumerate(cases):
        raw = render_photo(
            V2_PHOTO_VALUES,
            seed=41 + index,
            template=template,
            **options,
        )
        page = preprocess_image(raw, template)
        detection = page.detection.as_dict()

        assert detection["method"] == "feature_homography", label
        assert page.warnings == [], label
        assert page.canonical.shape == (template.height, template.width), label
        assert 0.55 <= detection["confidence"] <= 0.74, label
        assert detection["corners"] is not None, label
        assert len(detection["corners"]) == 4, label
        assert detection["orientation_shift"] is None, label
        assert detection["orientation_correlation"] is not None, label
        assert detection["orientation_correlation"] >= 0.25, label


def test_preprocess_feature_alignment_rejects_unrelated_image() -> None:
    template = load_template()
    rng = np.random.default_rng(44)
    noise = rng.integers(235, 256, size=(700, 560), dtype=np.uint8)
    noise[300:350, 250:300] = 25
    page = preprocess_image(_encode(Image.fromarray(noise, mode="L")), template)

    assert page.detection.method != "feature_homography"
    assert "page_frame_not_detected" in page.warnings
    assert page.canonical.shape == (template.height, template.width)
