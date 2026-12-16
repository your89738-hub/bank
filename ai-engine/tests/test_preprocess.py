from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image

from pipeline.preprocess import (
    ImageDecodeError,
    decode_image,
    preprocess_image,
)
from pipeline.template import load_template
from tools.synthetic_form import render_blank, render_scan

TEMPLATE = load_template()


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
