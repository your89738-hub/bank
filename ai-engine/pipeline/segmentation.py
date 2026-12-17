"""Shared ink segmentation for digit cells and checkboxes."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class InkResult:
    mask: np.ndarray
    ink_pixels: int
    ink_ratio: float
    bbox: tuple[int, int, int, int] | None
    width: int
    height: int


def extract_ink_mask(
    roi: np.ndarray,
    *,
    min_component_ratio: float = 0.004,
    discard_border_lines: bool = True,
) -> InkResult:
    """Isolate dark pen strokes inside a printed cell while ignoring grid lines.

    Illumination is flattened by dividing the cell by a morphological background
    estimate, then Otsu's threshold picks the ink. Small specks are dropped and long
    thin components touching the ROI edge (printed cell borders) are discarded.
    """
    if roi.ndim != 2:
        raise ValueError("ROI must be single-channel grayscale")
    height, width = roi.shape
    if height < 4 or width < 4:
        return InkResult(
            mask=np.zeros((height, width), dtype=np.uint8),
            ink_pixels=0,
            ink_ratio=0.0,
            bbox=None,
            width=width,
            height=height,
        )

    kernel_size = max(9, round(min(height, width) * 0.22) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
    background = cv2.morphologyEx(roi, cv2.MORPH_CLOSE, kernel)
    background = cv2.GaussianBlur(background, (0, 0), 2.5)
    background = np.maximum(background, 1)
    normalized = cv2.divide(roi, background, scale=255)

    softened = cv2.GaussianBlur(normalized, (3, 3), 0)
    threshold, _ = cv2.threshold(softened, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    cut = min(float(threshold), 220.0)
    binary = np.where(softened <= cut, 255, 0).astype(np.uint8)

    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    min_area = max(6, round(min_component_ratio * width * height))
    kept = np.zeros_like(binary)
    x_min = y_min = None
    x_max = y_max = None
    ink_pixels = 0

    for index in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[index])
        if area < min_area:
            continue
        touches_border = x <= 0 or y <= 0 or x + w >= width or y + h >= height
        if discard_border_lines:
            thin_horizontal = w >= 0.55 * width and h <= max(4, round(0.12 * height))
            thin_vertical = h >= 0.55 * height and w <= max(4, round(0.12 * width))
            # A partial printed cell border can enter the ROI as a short sliver
            # attached to an edge (e.g. 1px wide, 30px tall) without spanning the cell.
            border_sliver = touches_border and (
                w <= max(3, round(0.08 * width)) or h <= max(3, round(0.08 * height))
            )
            # Printed checkbox/cell outlines can sit a few pixels inside the ROI;
            # a large hollow *rectangular* frame (ink at all four bbox corners) is
            # a printed border, not a pen stroke. A large handwritten 0 has empty
            # bbox corners and is kept.
            hollow_frame = False
            if (
                w >= 0.75 * width
                and h >= 0.75 * height
                and area < 0.30 * w * h
            ):
                corner = max(1, min(3, min(w, h) // 10))
                component = labels == index
                corners = (
                    component[y : y + corner, x : x + corner],
                    component[y : y + corner, x + w - corner : x + w],
                    component[y + h - corner : y + h, x : x + corner],
                    component[y + h - corner : y + h, x + w - corner : x + w],
                )
                hollow_frame = all(bool(patch.any()) for patch in corners)
            if thin_horizontal or thin_vertical or border_sliver or hollow_frame:
                continue
        component = labels == index
        kept[component] = 255
        ink_pixels += area
        x_min = x if x_min is None else min(x_min, x)
        y_min = y if y_min is None else min(y_min, y)
        x_max = x + w if x_max is None else max(x_max, x + w)
        y_max = y + h if y_max is None else max(y_max, y + h)

    bbox = None
    if x_min is not None and y_min is not None and x_max is not None and y_max is not None:
        bbox = (x_min, y_min, x_max, y_max)
    return InkResult(
        mask=kept,
        ink_pixels=ink_pixels,
        ink_ratio=ink_pixels / float(width * height),
        bbox=bbox,
        width=width,
        height=height,
    )
