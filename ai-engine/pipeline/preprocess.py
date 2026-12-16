"""Image decoding, page-frame detection and perspective normalisation to the template."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from pipeline.template import FormTemplate

MAX_IMAGE_PIXELS = 50_000_000
MIN_IMAGE_SIDE = 100


class ImageDecodeError(ValueError):
    """The supplied bytes/path are not a usable raster image."""


@dataclass(frozen=True)
class PageDetection:
    method: str
    confidence: float
    corners: tuple[tuple[float, float], ...] | None = None
    area_ratio: float = 0.0

    def as_dict(self) -> dict[str, object]:
        return {
            "method": self.method,
            "confidence": round(self.confidence, 4),
            "area_ratio": round(self.area_ratio, 4),
            "corners": [[round(x, 2), round(y, 2)] for x, y in self.corners]
            if self.corners is not None
            else None,
        }


@dataclass
class PreprocessedPage:
    canonical: np.ndarray
    original_size: tuple[int, int]
    detection: PageDetection
    homography: list[list[float]]
    warnings: list[str] = field(default_factory=list)

    @property
    def alignment_confidence(self) -> float:
        return float(self.detection.confidence)


def decode_image(source: bytes | bytearray | str | Path) -> np.ndarray:
    """Decode PNG/JPEG/TIFF/WebP to 8-bit grayscale, honouring EXIF orientation."""
    if isinstance(source, (str, Path)):
        try:
            data = Path(source).read_bytes()
        except OSError as exc:
            raise ImageDecodeError(f"cannot read image file: {exc}") from exc
    elif isinstance(source, (bytes, bytearray, memoryview)):
        data = bytes(source)
    else:
        raise ImageDecodeError("image source must be bytes or a filesystem path")
    if not data:
        raise ImageDecodeError("image data is empty")

    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ImageDecodeError(
                    f"image has {image.width * image.height} pixels; limit is {MAX_IMAGE_PIXELS}"
                )
            image.load()
            image = ImageOps.exif_transpose(image)
            if image.mode in {"RGBA", "LA"} or (
                image.mode == "P" and "transparency" in image.info
            ):
                rgba = image.convert("RGBA")
                background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                background.alpha_composite(rgba)
                gray = background.convert("L")
            else:
                gray = image.convert("L")
            array = np.asarray(gray, dtype=np.uint8)
    except ImageDecodeError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ImageDecodeError(f"cannot decode image: {exc}") from exc

    if array.ndim != 2 or array.shape[0] < MIN_IMAGE_SIDE or array.shape[1] < MIN_IMAGE_SIDE:
        raise ImageDecodeError(
            f"image is too small ({array.shape[1]}x{array.shape[0]}); "
            f"minimum side is {MIN_IMAGE_SIDE}px"
        )
    return np.ascontiguousarray(array)


def _order_corners(points: np.ndarray) -> np.ndarray:
    pts = points.reshape(4, 2).astype(np.float32)
    sums = pts.sum(axis=1)
    diffs = pts[:, 0] - pts[:, 1]
    ordered = np.empty((4, 2), dtype=np.float32)
    ordered[0] = pts[int(np.argmin(sums))]  # top-left
    ordered[2] = pts[int(np.argmax(sums))]  # bottom-right
    ordered[1] = pts[int(np.argmax(diffs))]  # top-right
    ordered[3] = pts[int(np.argmin(diffs))]  # bottom-left
    if len({tuple(point) for point in ordered.tolist()}) != 4:
        raise ValueError("corner ordering collapsed")
    return ordered


def _polygon_area(points: np.ndarray) -> float:
    x = points[:, 0]
    y = points[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2.0)


def _quad_contours(binary: np.ndarray) -> list[np.ndarray]:
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return contours


def _candidate_quads(
    binary: np.ndarray, image_width: int, image_height: int
) -> list[tuple[float, np.ndarray]]:
    image_area = float(image_width * image_height)
    found: list[tuple[float, np.ndarray]] = []
    for contour in _quad_contours(binary):
        area = float(cv2.contourArea(contour))
        if area < 0.20 * image_area:
            continue
        perimeter = float(cv2.arcLength(contour, True))
        if perimeter <= 0:
            continue
        for epsilon in (0.015, 0.02, 0.03, 0.04):
            approx = cv2.approxPolyDP(contour, epsilon * perimeter, True)
            if len(approx) != 4 or not cv2.isContourConvex(approx):
                continue
            ordered = _order_corners(approx.reshape(4, 2))
            polygon_area = _polygon_area(ordered)
            if polygon_area < 0.20 * image_area:
                continue
            x0, y0 = ordered.min(axis=0)
            x1, y1 = ordered.max(axis=0)
            if (x1 - x0) < 0.45 * image_width or (y1 - y0) < 0.45 * image_height:
                continue
            found.append((polygon_area, ordered))
            break
    found.sort(key=lambda item: item[0], reverse=True)
    return found


def _detect_quad(gray: np.ndarray, template: FormTemplate) -> PageDetection | None:
    height, width = gray.shape
    scale = min(1.0, 1100.0 / max(height, width))
    if scale < 1.0:
        work = cv2.resize(
            gray,
            (max(1, round(width * scale)), max(1, round(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = gray
    work_h, work_w = work.shape
    work_area = float(work_h * work_w)
    blurred = cv2.medianBlur(work, 5)

    _, otsu = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    kernel = np.ones((5, 5), np.uint8)
    closed = cv2.morphologyEx(otsu, cv2.MORPH_CLOSE, kernel, iterations=1)
    candidates = _candidate_quads(closed, work_w, work_h)

    if not candidates:
        edges = cv2.Canny(blurred, 50, 150)
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
        candidates = _candidate_quads(edges, work_w, work_h)

    if not candidates:
        return None

    area, ordered = candidates[0]
    ordered = ordered / scale
    area_ratio = area / work_area
    frame_aspect = template.page_frame.width / template.page_frame.height
    xs = ordered[:, 0]
    ys = ordered[:, 1]
    bbox_w = float(np.ptp(xs))
    bbox_h = float(np.ptp(ys))
    if bbox_w <= 0 or bbox_h <= 0:
        return None
    aspect = bbox_w / bbox_h
    aspect_error = abs(float(np.log(max(aspect, 1e-6) / frame_aspect)))
    confidence = max(0.55, min(0.96, 0.94 - 0.35 * aspect_error))
    corners = tuple((float(x), float(y)) for x, y in ordered)
    return PageDetection(
        method="quad",
        confidence=round(confidence, 4),
        corners=corners,
        area_ratio=round(area_ratio, 4),
    )


def _ink_bbox(gray: np.ndarray) -> tuple[float, float, float, float] | None:
    height, width = gray.shape
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    points = cv2.findNonZero(opened)
    if points is None or len(points) < 80:
        return None
    x, y, w, h = cv2.boundingRect(points)
    if w < 0.35 * width or h < 0.35 * height:
        return None
    return float(x), float(y), float(x + w), float(y + h)


def preprocess_image(
    source: bytes | bytearray | str | Path,
    template: FormTemplate,
) -> PreprocessedPage:
    gray = decode_image(source)
    height, width = gray.shape
    detection = _detect_quad(gray, template)
    warnings: list[str] = []

    if detection is not None and detection.corners is not None:
        src = np.float32(detection.corners)
        frame = template.page_frame
        dst = np.float32(
            [
                [frame.x, frame.y],
                [frame.x2, frame.y],
                [frame.x2, frame.y2],
                [frame.x, frame.y2],
            ]
        )
    else:
        bbox = _ink_bbox(gray)
        frame = template.page_frame
        if bbox is not None:
            x0, y0, x1, y1 = bbox
            aspect = (x1 - x0) / (y1 - y0)
            frame_aspect = frame.width / frame.height
            aspect_error = abs(float(np.log(aspect / frame_aspect)))
            if aspect_error < 0.30:
                src = np.float32([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
                dst = np.float32(
                    [
                        [frame.x, frame.y],
                        [frame.x2, frame.y],
                        [frame.x2, frame.y2],
                        [frame.x, frame.y2],
                    ]
                )
                detection = PageDetection(
                    method="ink_bbox",
                    confidence=0.40,
                    area_ratio=round(((x1 - x0) * (y1 - y0)) / float(width * height), 4),
                )
                warnings.append("page_frame_not_detected")
            else:
                src = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
                dst = np.float32(
                    [
                        [0, 0],
                        [template.width - 1, 0],
                        [template.width - 1, template.height - 1],
                        [0, template.height - 1],
                    ]
                )
                detection = PageDetection(method="full_frame", confidence=0.25, area_ratio=1.0)
                warnings.append("page_frame_not_detected")
        else:
            src = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
            dst = np.float32(
                [
                    [0, 0],
                    [template.width - 1, 0],
                    [template.width - 1, template.height - 1],
                    [0, template.height - 1],
                ]
            )
            detection = PageDetection(method="full_frame", confidence=0.25, area_ratio=1.0)
            warnings.append("page_frame_not_detected")

    matrix = cv2.getPerspectiveTransform(src, dst)
    canonical = cv2.warpPerspective(
        gray,
        matrix,
        (template.width, template.height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )
    return PreprocessedPage(
        canonical=canonical,
        original_size=(width, height),
        detection=detection,
        homography=matrix.tolist(),
        warnings=warnings,
    )
