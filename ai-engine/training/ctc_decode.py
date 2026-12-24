"""CTC decoding helpers for offline validation (greedy and prefix beam search).

Pure Python/NumPy so it can be unit-tested without PyTorch. The runtime ONNX recognizer
keeps greedy decoding for predictable CPU cost; beam search is a validation-time option.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

_NEG_INF = float("-inf")


def _logadd(left: float, right: float) -> float:
    if left == _NEG_INF:
        return right
    if right == _NEG_INF:
        return left
    high, low = (left, right) if left >= right else (right, left)
    return high + math.log1p(math.exp(low - high))


def _row_log_probabilities(matrix: np.ndarray) -> np.ndarray | None:
    """Turn a [time, class] probability matrix into normalised log probabilities."""
    clipped = np.clip(matrix, 0.0, None)
    totals = clipped.sum(axis=1, keepdims=True)
    if not np.all(totals > 0.0):
        return None
    normalised = clipped / totals
    with np.errstate(divide="ignore"):
        return np.log(normalised)


def _add_beam(
    beams: dict[tuple[int, ...], tuple[float, float]],
    prefix: tuple[int, ...],
    blank: float,
    non_blank: float,
) -> None:
    old_blank, old_non_blank = beams.get(prefix, (_NEG_INF, _NEG_INF))
    beams[prefix] = (_logadd(old_blank, blank), _logadd(old_non_blank, non_blank))


def greedy_decode(probabilities: np.ndarray, vocabulary: Sequence[str]) -> tuple[str, float]:
    """Collapse repeated window classes, then drop the blank class (index 0)."""
    glyphs: list[str] = []
    confidences: list[float] = []
    previous = -1
    for row in probabilities:
        index = int(np.argmax(row))
        probability = float(row[index])
        if index != previous:
            if index != 0 and index < len(vocabulary):
                glyphs.append(str(vocabulary[index]))
                confidences.append(probability)
            previous = index
    if not glyphs:
        return "", 0.0
    return "".join(glyphs), float(np.mean(confidences))


def beam_search_decode(
    probabilities: np.ndarray,
    vocabulary: Sequence[str],
    *,
    beam_width: int = 5,
) -> tuple[str, float]:
    """CTC prefix beam search over per-frame class probabilities.

    Works in log space so long lines do not underflow. Each beam keeps separate
    probabilities for prefixes ending in blank / non-blank, and merging uses log-add.
    """
    matrix = np.asarray(probabilities, dtype=np.float64)
    if matrix.ndim != 2 or matrix.shape[0] == 0 or matrix.shape[1] == 0:
        return "", 0.0
    width = max(1, int(beam_width))
    if width == 1:
        return greedy_decode(matrix, vocabulary)
    log_probs = _row_log_probabilities(matrix)
    if log_probs is None:
        return "", 0.0
    classes = log_probs.shape[1]
    beams: dict[tuple[int, ...], tuple[float, float]] = {(): (0.0, _NEG_INF)}
    for frame in log_probs:
        next_beams: dict[tuple[int, ...], tuple[float, float]] = {}
        for prefix, (p_blank, p_non_blank) in beams.items():
            total = _logadd(p_blank, p_non_blank)
            last = prefix[-1] if prefix else -1
            for index in range(classes):
                frame_log = float(frame[index])
                if frame_log == _NEG_INF:
                    continue
                if index == 0:
                    _add_beam(next_beams, prefix, total + frame_log, _NEG_INF)
                elif index == last:
                    # Repeating the last label extends only after a blank.
                    _add_beam(next_beams, prefix, _NEG_INF, p_non_blank + frame_log)
                    _add_beam(
                        next_beams,
                        prefix + (index,),
                        _NEG_INF,
                        p_blank + frame_log,
                    )
                else:
                    _add_beam(
                        next_beams,
                        prefix + (index,),
                        _NEG_INF,
                        total + frame_log,
                    )
        ranked = sorted(
            next_beams.items(),
            key=lambda item: _logadd(item[1][0], item[1][1]),
            reverse=True,
        )
        beams = dict(ranked[:width])
    best_prefix, (best_blank, best_non_blank) = max(
        beams.items(), key=lambda item: _logadd(item[1][0], item[1][1])
    )
    text = "".join(
        str(vocabulary[index]) for index in best_prefix if 0 < index < len(vocabulary)
    )
    score = math.exp(min(0.0, _logadd(best_blank, best_non_blank)))
    return text, min(1.0, max(0.0, score))


__all__ = ["beam_search_decode", "greedy_decode"]
