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

# Orientation matching compares a normalized thumbnail of each candidate warp with
# the template's blank reference image (D46).
ORIENTATION_THUMB_WIDTH = 100
ORIENTATION_THUMB_HEIGHT = 141
MIN_ORIENTATION_CORRELATION = 0.55
MIN_ORIENTATION_MARGIN = 0.15

# Candidate quads are ranked by polygon area penalised for aspect-ratio mismatch.
# The strong penalty keeps an inner printed form frame ahead of a larger outer
# scanner-bed rectangle when both are visible (D46).
ASPECT_PENALTY = 12.0

# Local feature-homography fallback for real phone photos (D49). It runs only when
# the primary quad/orientation path is unreliable, uses OpenCV SIFT locally (no
# external service) and withholds values unless the homography is strongly supported
# and geometrically plausible. Feature-derived confidence is capped below the 0.75
# low-confidence threshold so every such read is visibly marked for human review.
FEATURE_MAX_SIDE = 1400
FEATURE_NFEATURES = 5000
FEATURE_RATIO_TEST = 0.75
FEATURE_RANSAC_THRESHOLD = 5.0
MIN_FEATURE_GOOD_MATCHES = 24
MIN_FEATURE_INLIERS = 40
MIN_FEATURE_INLIER_RATIO = 0.25
MIN_FEATURE_CORRELATION = 0.25
MIN_FEATURE_AREA_RATIO = 0.15
MAX_FEATURE_AREA_RATIO = 3.0
MIN_FEATURE_OVERLAP_RATIO = 0.50
MIN_FEATURE_OVERLAP_IMAGE_RATIO = 0.15
MIN_FEATURE_ALIGNMENT_CONFIDENCE = 0.55
MAX_FEATURE_ALIGNMENT_CONFIDENCE = 0.74
FEATURE_INLIER_SATURATION = 100.0


class ImageDecodeError(ValueError):
    """The supplied bytes/path are not a usable raster image."""


@dataclass(frozen=True)
class PageDetection:
    method: str
    confidence: float
    corners: tuple[tuple[float, float], ...] | None = None
    area_ratio: float = 0.0
    orientation_shift: int | None = None
    orientation_correlation: float | None = None
    orientation_margin: float | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "method": self.method,
            "confidence": round(self.confidence, 4),
            "area_ratio": round(self.area_ratio, 4),
            "corners": [[round(x, 2), round(y, 2)] for x, y in self.corners]
            if self.corners is not None
            else None,
            "orientation_shift": self.orientation_shift,
            "orientation_correlation": round(self.orientation_correlation, 4)
            if self.orientation_correlation is not None
            else None,
            "orientation_margin": round(self.orientation_margin, 4)
            if self.orientation_margin is not None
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


def _side_aspect(ordered: np.ndarray) -> float | None:
    """Aspect from average opposite side lengths (not the axis-aligned bbox)."""
    width = (
        float(np.linalg.norm(ordered[1] - ordered[0]))
        + float(np.linalg.norm(ordered[2] - ordered[3]))
    ) / 2.0
    height = (
        float(np.linalg.norm(ordered[3] - ordered[0]))
        + float(np.linalg.norm(ordered[2] - ordered[1]))
    ) / 2.0
    if width <= 0 or height <= 0:
        return None
    return width / height


def _aspect_error(aspect: float, frame_aspect: float) -> float:
    """Distance to the template aspect, allowing 90-degree page rotation."""
    direct = abs(float(np.log(aspect / frame_aspect)))
    rotated = abs(float(np.log(aspect * frame_aspect)))
    return min(direct, rotated)


def _candidate_quads(
    binary: np.ndarray, image_width: int, image_height: int, frame_aspect: float
) -> list[tuple[float, float, np.ndarray]]:
    image_area = float(image_width * image_height)
    found: list[tuple[float, float, np.ndarray]] = []
    # RETR_LIST keeps nested contours so an inner printed form frame is not hidden
    # by a larger outer rectangle (scanner bed, folder edge).
    contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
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
            try:
                ordered = _order_corners(approx.reshape(4, 2))
            except ValueError:
                continue
            polygon_area = _polygon_area(ordered)
            if polygon_area < 0.20 * image_area:
                continue
            x0, y0 = ordered.min(axis=0)
            x1, y1 = ordered.max(axis=0)
            if (x1 - x0) < 0.45 * image_width or (y1 - y0) < 0.45 * image_height:
                continue
            aspect = _side_aspect(ordered)
            if aspect is None:
                continue
            found.append((polygon_area, _aspect_error(aspect, frame_aspect), ordered))
            break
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

    # Flatten shadows/vignettes before thresholding so a gradient across the scan
    # does not cut the page frame into fragments.
    background_size = max(15, round(min(work_h, work_w) * 0.06) | 1)
    background = cv2.morphologyEx(
        work,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (background_size, background_size)),
    )
    background = cv2.GaussianBlur(background, (0, 0), 5)
    normalized = cv2.divide(work, np.maximum(background, 1), scale=255)
    blurred = cv2.medianBlur(normalized, 5)

    frame_aspect = template.page_frame.width / template.page_frame.height
    _, otsu = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    closed = cv2.morphologyEx(otsu, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8), iterations=1)
    candidates = _candidate_quads(closed, work_w, work_h, frame_aspect)

    edges = cv2.Canny(blurred, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8), iterations=1)
    candidates.extend(_candidate_quads(edges, work_w, work_h, frame_aspect))

    if candidates:
        polygon_area, aspect_error, ordered = max(
            candidates,
            key=lambda item: item[0] * float(np.exp(-ASPECT_PENALTY * item[1])),
        )
    else:
        fallback = _low_contrast_candidates(work, work_w, work_h, frame_aspect)
        if fallback:
            # Prefer a stable threshold response: later thresholds only replace the
            # current pick when they add a meaningful area (1%), not scan noise.
            chosen = fallback[0]
            chosen_score = chosen[0] * float(np.exp(-ASPECT_PENALTY * chosen[1]))
            for candidate in fallback[1:]:
                score = candidate[0] * float(np.exp(-ASPECT_PENALTY * candidate[1]))
                if score > chosen_score * 1.01:
                    chosen = candidate
                    chosen_score = score
            polygon_area, aspect_error, ordered = chosen
        else:
            return None
    ordered = ordered / scale
    area_ratio = polygon_area / work_area
    confidence = max(0.55, min(0.96, 0.94 - 0.35 * aspect_error))
    corners = tuple((float(x), float(y)) for x, y in ordered)
    return PageDetection(
        method="quad",
        confidence=round(confidence, 4),
        corners=corners,
        area_ratio=round(area_ratio, 4),
    )


# Low-contrast scans (e.g. a clean 200-DPI render of the printed form) can fail
# Otsu/Canny structure detection because the printed frame is only ~25 grey levels
# below the paper. Only when the primary pass finds no quad, sweep a fixed range of
# absolute thresholds on the resized greyscale image with a small closing kernel.
LOW_CONTRAST_THRESHOLDS = tuple(range(190, 221, 5))
LOW_CONTRAST_KERNEL = np.ones((3, 3), np.uint8)


def _robust_rect_quad(contour: np.ndarray) -> np.ndarray | None:
    rect = cv2.minAreaRect(contour)
    (_, _), (rect_w, rect_h), angle = rect
    if rect_w <= 0 or rect_h <= 0:
        return None
    normalized = abs(angle) % 90.0
    normalized = min(normalized, 90.0 - normalized)
    # Nearly axis-aligned frames use their bounding rectangle so a blank reference
    # scan warps to itself without a needless sub-pixel rotation.
    if normalized < 2.0:
        x, y, w, h = cv2.boundingRect(contour)
        corners = np.float32([[x, y], [x + w, y], [x + w, y + h], [x, y + h]])
    else:
        corners = np.float32(cv2.boxPoints(rect))
    try:
        return _order_corners(corners)
    except ValueError:
        return None


def _low_contrast_candidates(
    work: np.ndarray, image_width: int, image_height: int, frame_aspect: float
) -> list[tuple[float, float, np.ndarray]]:
    image_area = float(image_width * image_height)
    found: list[tuple[float, float, np.ndarray]] = []
    for threshold in LOW_CONTRAST_THRESHOLDS:
        _, binary = cv2.threshold(work, threshold, 255, cv2.THRESH_BINARY_INV)
        closed = cv2.morphologyEx(
            binary, cv2.MORPH_CLOSE, LOW_CONTRAST_KERNEL, iterations=1
        )
        contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        best: tuple[float, float, float, np.ndarray] | None = None
        for contour in contours:
            area = float(cv2.contourArea(contour))
            if area < 0.20 * image_area:
                continue
            ordered = _robust_rect_quad(contour)
            if ordered is None:
                continue
            polygon_area = _polygon_area(ordered)
            x0, y0 = ordered.min(axis=0)
            x1, y1 = ordered.max(axis=0)
            if (x1 - x0) < 0.45 * image_width or (y1 - y0) < 0.45 * image_height:
                continue
            aspect = _side_aspect(ordered)
            if aspect is None:
                continue
            error = _aspect_error(aspect, frame_aspect)
            score = polygon_area * float(np.exp(-ASPECT_PENALTY * error))
            if best is None or score > best[0]:
                best = (score, polygon_area, error, ordered)
        if best is not None:
            found.append((best[1], best[2], best[3]))
    return found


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


def _normalized_thumbnail(gray: np.ndarray) -> np.ndarray:
    small = cv2.resize(
        gray,
        (ORIENTATION_THUMB_WIDTH, ORIENTATION_THUMB_HEIGHT),
        interpolation=cv2.INTER_AREA,
    ).astype(np.float32)
    background = cv2.GaussianBlur(small, (0, 0), 8)
    normalized = cv2.divide(small, np.maximum(background, 1), scale=255)
    softened = cv2.GaussianBlur(normalized, (3, 3), 0)
    centered = softened - float(softened.mean())
    return centered / (float(np.linalg.norm(centered)) + 1e-9)


def _load_reference_image(template: FormTemplate) -> np.ndarray | None:
    path = template.reference_image
    if path is None:
        return None
    try:
        with Image.open(path) as image:
            reference = np.asarray(image.convert("L"), dtype=np.uint8)
    except OSError:
        return None
    if reference.shape != (template.height, template.width):
        return None
    return np.ascontiguousarray(reference)


def _warp(gray: np.ndarray, matrix: np.ndarray, template: FormTemplate) -> np.ndarray:
    return cv2.warpPerspective(
        gray,
        matrix,
        (template.width, template.height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )


def _project_corners(
    matrix: np.ndarray, width: int, height: int
) -> np.ndarray:
    corners = np.float32(
        [
            [[0.0, 0.0]],
            [[width - 1.0, 0.0]],
            [[width - 1.0, height - 1.0]],
            [[0.0, height - 1.0]],
        ]
    )
    return cv2.perspectiveTransform(corners, matrix).reshape(4, 2)


def _is_convex_quad(points: np.ndarray) -> bool:
    pts = points.reshape(4, 2)
    signs: list[bool] = []
    for index in range(4):
        a = pts[index]
        b = pts[(index + 1) % 4]
        c = pts[(index + 2) % 4]
        cross = float(
            (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        )
        if abs(cross) < 1e-6:
            return False
        signs.append(cross > 0)
    return all(signs) or not any(signs)


def _feature_geometry_is_plausible(
    quad: np.ndarray, image_width: int, image_height: int
) -> bool:
    if not np.all(np.isfinite(quad)) or not _is_convex_quad(quad):
        return False
    image_area = float(image_width * image_height)
    if image_area <= 0:
        return False
    quad_area = _polygon_area(quad.astype(np.float32))
    if quad_area <= 0:
        return False
    area_ratio = quad_area / image_area
    if not MIN_FEATURE_AREA_RATIO <= area_ratio <= MAX_FEATURE_AREA_RATIO:
        return False
    image_rect = np.float32(
        [
            [0.0, 0.0],
            [image_width - 1.0, 0.0],
            [image_width - 1.0, image_height - 1.0],
            [0.0, image_height - 1.0],
        ]
    )
    try:
        overlap = float(
            cv2.intersectConvexConvex(quad.astype(np.float32), image_rect)[0]
        )
    except cv2.error:
        return False
    return (
        overlap >= MIN_FEATURE_OVERLAP_RATIO * quad_area
        and overlap >= MIN_FEATURE_OVERLAP_IMAGE_RATIO * image_area
    )


def _feature_align(
    gray: np.ndarray,
    template: FormTemplate,
    reference_image: np.ndarray,
) -> tuple[PageDetection, np.ndarray, np.ndarray] | None:
    """Align a photo to the canonical template using local SIFT features (D49)."""
    sift_factory = getattr(cv2, "SIFT_create", None)
    if sift_factory is None:
        return None
    height, width = gray.shape
    scale = min(1.0, FEATURE_MAX_SIDE / max(height, width))
    if scale < 1.0:
        work_width = max(1, round(width * scale))
        work_height = max(1, round(height * scale))
        work = cv2.resize(
            gray, (work_width, work_height), interpolation=cv2.INTER_AREA
        )
    else:
        work = gray
        work_width, work_height = width, height

    try:
        sift = sift_factory(nfeatures=FEATURE_NFEATURES)
        ref_kp, ref_des = sift.detectAndCompute(reference_image, None)
        kp, des = sift.detectAndCompute(work, None)
    except (AttributeError, cv2.error):
        return None
    if (
        ref_des is None
        or des is None
        or len(ref_kp) < 2
        or len(kp) < 2
        or len(ref_des) < 2
        or len(des) < 2
    ):
        return None

    matcher = cv2.BFMatcher(cv2.NORM_L2)
    try:
        knn = matcher.knnMatch(ref_des, des, k=2)
    except cv2.error:
        return None
    good = [
        pair[0]
        for pair in knn
        if len(pair) == 2 and pair[0].distance < FEATURE_RATIO_TEST * pair[1].distance
    ]
    if len(good) < MIN_FEATURE_GOOD_MATCHES:
        return None
    src = np.float32([ref_kp[match.queryIdx].pt for match in good]).reshape(-1, 1, 2)
    dst = np.float32([kp[match.trainIdx].pt for match in good]).reshape(-1, 1, 2)
    try:
        homography, mask = cv2.findHomography(
            src, dst, cv2.RANSAC, FEATURE_RANSAC_THRESHOLD
        )
    except cv2.error:
        return None
    if homography is None or mask is None:
        return None
    inliers = int(mask.ravel().sum())
    if inliers < MIN_FEATURE_INLIERS:
        return None
    if inliers / len(good) < MIN_FEATURE_INLIER_RATIO:
        return None
    if not np.all(np.isfinite(homography)) or abs(float(np.linalg.det(homography))) < 1e-9:
        return None
    quad_work = _project_corners(homography, template.width, template.height)
    if not _feature_geometry_is_plausible(quad_work, work_width, work_height):
        return None

    if scale < 1.0:
        scale_x = width / float(work_width)
        scale_y = height / float(work_height)
        to_full = np.array(
            [[scale_x, 0.0, 0.0], [0.0, scale_y, 0.0], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )
        homography_full = to_full @ homography
    else:
        homography_full = homography.astype(np.float64)
    if (
        not np.all(np.isfinite(homography_full))
        or abs(float(np.linalg.det(homography_full))) < 1e-9
    ):
        return None
    matrix = np.linalg.inv(homography_full)
    canonical = _warp(gray, matrix, template)

    correlation = float(
        np.sum(
            _normalized_thumbnail(canonical)
            * _normalized_thumbnail(reference_image)
        )
    )
    if not np.isfinite(correlation) or correlation < MIN_FEATURE_CORRELATION:
        return None
    inlier_score = min(1.0, inliers / FEATURE_INLIER_SATURATION)
    correlation_score = max(0.0, min(1.0, correlation))
    confidence = 0.50 + 0.18 * inlier_score + 0.12 * correlation_score
    confidence = max(
        MIN_FEATURE_ALIGNMENT_CONFIDENCE,
        min(MAX_FEATURE_ALIGNMENT_CONFIDENCE, confidence),
    )
    corners_full = _project_corners(homography_full, template.width, template.height)
    image_area = float(width * height)
    area_ratio = _polygon_area(corners_full) / image_area if image_area > 0 else 0.0
    detection = PageDetection(
        method="feature_homography",
        confidence=round(confidence, 4),
        corners=tuple((float(x), float(y)) for x, y in corners_full),
        area_ratio=round(float(area_ratio), 4),
        orientation_shift=None,
        orientation_correlation=round(correlation, 4),
        orientation_margin=None,
    )
    return detection, matrix, canonical


def preprocess_image(
    source: bytes | bytearray | str | Path,
    template: FormTemplate,
) -> PreprocessedPage:
    gray = decode_image(source)
    height, width = gray.shape
    detection = _detect_quad(gray, template)
    warnings: list[str] = []
    frame = template.page_frame
    dst = np.float32(
        [
            [frame.x, frame.y],
            [frame.x2, frame.y],
            [frame.x2, frame.y2],
            [frame.x, frame.y2],
        ]
    )
    reference_image = _load_reference_image(template)
    reference_thumbnail = (
        _normalized_thumbnail(reference_image)
        if reference_image is not None
        else None
    )

    if detection is not None and detection.corners is not None:
        src = np.float32(detection.corners)
        if reference_thumbnail is None:
            matrix = cv2.getPerspectiveTransform(src, dst)
            canonical = _warp(gray, matrix, template)
            warnings.append("page_orientation_unverified")
        else:
            best_shift = 0
            best_corr = -2.0
            second_corr = -2.0
            best_matrix = None
            best_canonical = None
            for shift in range(4):
                shifted_src = np.roll(src, -shift, axis=0)
                candidate_matrix = cv2.getPerspectiveTransform(shifted_src, dst)
                candidate_canonical = _warp(gray, candidate_matrix, template)
                corr = float(
                    np.sum(_normalized_thumbnail(candidate_canonical) * reference_thumbnail)
                )
                if corr > best_corr:
                    second_corr = best_corr
                    best_corr = corr
                    best_shift = shift
                    best_matrix = candidate_matrix
                    best_canonical = candidate_canonical
                elif corr > second_corr:
                    second_corr = corr
            assert best_matrix is not None and best_canonical is not None
            margin = best_corr - second_corr if second_corr > -1.5 else 0.0
            detection = PageDetection(
                method=detection.method,
                confidence=detection.confidence,
                corners=detection.corners,
                area_ratio=detection.area_ratio,
                orientation_shift=best_shift,
                orientation_correlation=best_corr,
                orientation_margin=margin,
            )
            matrix = best_matrix
            canonical = best_canonical
            if (
                best_corr < MIN_ORIENTATION_CORRELATION
                or margin < MIN_ORIENTATION_MARGIN
            ):
                warnings.append("page_orientation_suspect")
    else:
        bbox = _ink_bbox(gray)
        if bbox is not None:
            x0, y0, x1, y1 = bbox
            aspect = (x1 - x0) / (y1 - y0)
            frame_aspect = frame.width / frame.height
            aspect_error = abs(float(np.log(aspect / frame_aspect)))
            if aspect_error < 0.30:
                src = np.float32([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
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
        canonical = _warp(gray, matrix, template)

    if warnings and reference_image is not None:
        fallback = _feature_align(gray, template, reference_image)
        if fallback is not None:
            detection, matrix, canonical = fallback
            warnings = []

    return PreprocessedPage(
        canonical=canonical,
        original_size=(width, height),
        detection=detection,
        homography=matrix.tolist(),
        warnings=warnings,
    )
