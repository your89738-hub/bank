"""Torch-free learning-rate schedule for the offline CTC trainer."""

from __future__ import annotations

import math


def learning_rate_for_epoch(
    base_learning_rate: float,
    epoch: int,
    epochs: int,
    *,
    warmup_epochs: int = 0,
    min_ratio: float = 0.02,
) -> float:
    """Linear warm-up followed by cosine decay to ``base * min_ratio``.

    ``epoch`` is 1-based. Values outside the schedule are clamped so a resumed run with
    an out-of-range epoch still gets a sensible learning rate.
    """
    if base_learning_rate <= 0.0:
        raise ValueError("base_learning_rate must be positive")
    total = max(1, int(epochs))
    current = min(total, max(1, int(epoch)))
    warmup = min(total - 1, max(0, int(warmup_epochs)))
    floor = min(1.0, max(0.0, float(min_ratio)))
    if warmup > 0 and current <= warmup:
        return base_learning_rate * current / warmup
    span = max(1, total - warmup)
    progress = min(1.0, max(0.0, (current - warmup) / span))
    cosine = 0.5 * (1.0 + math.cos(math.pi * progress))
    factor = floor + (1.0 - floor) * cosine
    return base_learning_rate * factor


__all__ = ["learning_rate_for_epoch"]
