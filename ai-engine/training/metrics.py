"""Text metrics for handwriting recognition evaluation (CER/WER).

Pure Python, no dependencies. Character Error Rate is the primary metric for Myanmar
script (no word spaces); Word Error Rate is reported for completeness.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence


def edit_distance(reference: Sequence[object] | str, hypothesis: Sequence[object] | str) -> int:
    """Levenshtein distance (insertions, deletions, substitutions) in O(min) memory."""
    ref = list(reference)
    hyp = list(hypothesis)
    if len(ref) < len(hyp):
        ref, hyp = hyp, ref
    previous = list(range(len(hyp) + 1))
    for row, ref_item in enumerate(ref, start=1):
        current = [row]
        for column, hyp_item in enumerate(hyp, start=1):
            current.append(
                min(
                    previous[column] + 1,  # deletion
                    current[column - 1] + 1,  # insertion
                    previous[column - 1] + (ref_item != hyp_item),  # substitution
                )
            )
        previous = current
    return previous[-1]


def character_error_rate(reference: str, hypothesis: str) -> float:
    """Edit distance divided by the reference length (1.0 when the reference is empty)."""
    if not reference:
        return 0.0 if not hypothesis else 1.0
    return edit_distance(reference, hypothesis) / len(reference)


def word_error_rate(reference: str, hypothesis: str) -> float:
    ref_words = reference.split()
    hyp_words = hypothesis.split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    return edit_distance(ref_words, hyp_words) / len(ref_words)


def aggregate_character_error_rate(
    pairs: Iterable[tuple[str, str]],
) -> float | None:
    """Corpus CER: total edits over total reference characters (not a mean of ratios)."""
    edits = 0
    characters = 0
    any_pair = False
    for reference, hypothesis in pairs:
        any_pair = True
        edits += edit_distance(reference, hypothesis)
        characters += len(reference)
    if not any_pair or characters == 0:
        return None
    return round(edits / characters, 4)


def exact_match_accuracy(pairs: Iterable[tuple[str, str]]) -> float | None:
    total = 0
    correct = 0
    for reference, hypothesis in pairs:
        total += 1
        if reference == hypothesis:
            correct += 1
    return None if total == 0 else round(correct / total, 4)


__all__ = [
    "aggregate_character_error_rate",
    "character_error_rate",
    "edit_distance",
    "exact_match_accuracy",
    "word_error_rate",
]
